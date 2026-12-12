#!/usr/bin/env bash
# Prueba de humo de la imagen CANDIDATA (aún no publicada) en un cluster Kind efímero.
#
# Variables:
#   IMAGE_REF       obligatoria. <repo>:<sha40>, la referencia exacta que se publicará.
#   IMAGE_ARCHIVE   docker-archive (.tar) con esa imagen. Si falta, se usa la imagen
#                   del Docker local (kind load docker-image), útil en una máquina.
#   KIND_NODE_IMAGE imagen del nodo Kind (CI la fija por digest).
#   SMOKE_TIMEOUT   espera máxima de readiness por Deployment (por defecto 180s).
#   SMOKE_ARTIFACTS_DIR carpeta de diagnóstico (por defecto ./smoke-artifacts).
#   SMOKE_PORT      puerto local del port-forward (por defecto 18001).
#   KEEP_CLUSTER=1  no borrar el cluster al terminar (solo depuración local).
#
# Solo usa el contexto kind-<cluster> que este script crea; nunca toca otro cluster.
# Las credenciales de Mongo se generan aquí, viven solo en ese cluster y no se imprimen.
set -euo pipefail

: "${IMAGE_REF:?Definir IMAGE_REF=<repo>:<sha40>}"
SHA="${IMAGE_REF##*:}"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "ERROR: IMAGE_REF debe terminar en el SHA completo del commit" >&2; exit 2; }
IMAGE_REPO="${IMAGE_REF%:*}"

CI_DIR="$(cd "$(dirname "$0")" && pwd)"
CLUSTER="${KIND_CLUSTER_NAME:-audits-smoke-$(date +%s)-$$}"
NS="${SMOKE_NAMESPACE:-audits-smoke}"
TIMEOUT="${SMOKE_TIMEOUT:-180s}"
PORT="${SMOKE_PORT:-18001}"
ART="${SMOKE_ARTIFACTS_DIR:-$PWD/smoke-artifacts}"
mkdir -p "$ART"
K=(kubectl --context "kind-$CLUSTER" -n "$NS")
PF_PID=""
CREATED=0

log() { printf '[smoke %s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
fail() { log "FALLA: $*"; exit 1; }

recolectar() {
  [[ "$CREATED" == 1 ]] || return 0
  log "Recolectando diagnóstico en $ART"
  "${K[@]}" get all,configmaps,endpoints -o wide > "$ART/recursos.txt" 2>&1 || true
  "${K[@]}" get secrets > "$ART/secrets-solo-nombres.txt" 2>&1 || true
  "${K[@]}" get events --sort-by=.lastTimestamp > "$ART/eventos.txt" 2>&1 || true
  "${K[@]}" describe pods > "$ART/pods-describe.txt" 2>&1 || true
  "${K[@]}" logs -l app=audits-api --all-containers --prefix --tail=-1 > "$ART/logs-audits-api.jsonl" 2>&1 || true
  "${K[@]}" logs -l app=audits-api --all-containers --prefix --previous > "$ART/logs-audits-api-previos.txt" 2>&1 || true
  "${K[@]}" logs deploy/mongo-smoke --tail=300 > "$ART/logs-mongo-smoke.txt" 2>&1 || true
}

limpiar() {
  local estado=$?
  if [[ -n "$PF_PID" ]]; then kill "$PF_PID" 2>/dev/null || true; wait "$PF_PID" 2>/dev/null || true; fi
  recolectar
  if [[ "$CREATED" == 1 && "${KEEP_CLUSTER:-0}" != 1 ]]; then
    log "Eliminando cluster efímero $CLUSTER"
    kind delete cluster --name "$CLUSTER" >/dev/null 2>&1 || true
  fi
  if [[ $estado -eq 0 ]]; then log "RESULTADO: humo OK para $IMAGE_REF"; else log "RESULTADO: humo FALLIDO (exit $estado); no se debe publicar"; fi
  exit $estado
}
trap limpiar EXIT

if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  fail "ya existe un cluster llamado $CLUSTER; no se reutiliza ni se borra un cluster ajeno"
fi

log "Creando cluster Kind $CLUSTER"
kind create cluster --name "$CLUSTER" ${KIND_NODE_IMAGE:+--image "$KIND_NODE_IMAGE"} --wait 120s
CREATED=1

log "Cargando imagen candidata $IMAGE_REF (no se descarga de GHCR)"
if [[ -n "${IMAGE_ARCHIVE:-}" ]]; then
  kind load image-archive "$IMAGE_ARCHIVE" --name "$CLUSTER"
else
  kind load docker-image "$IMAGE_REF" --name "$CLUSTER"
fi

log "Renderizando manifiestos del módulo (perfil smoke)"
AUDITS_IMAGE_REPO="$IMAGE_REPO" SMOKE_NAMESPACE="$NS" bash "$CI_DIR/render.sh" --sha "$SHA" --perfil smoke > "$ART/manifiestos-smoke.yaml"

kubectl --context "kind-$CLUSTER" create namespace "$NS" --save-config >/dev/null
# Credenciales aleatorias de un solo uso. Se pasan por stdin/archivo temporal, no por argumentos.
MONGO_USER="audits-smoke"
MONGO_PASS="$(openssl rand -hex 24)"
[[ -n "${GITHUB_ACTIONS:-}" ]] && echo "::add-mask::$MONGO_PASS"
DB_URI="mongodb://${MONGO_USER}:${MONGO_PASS}@mongo-smoke.${NS}.svc.cluster.local:27017/?authSource=admin"
SECRETS="$(mktemp)"
chmod 600 "$SECRETS"
cat > "$SECRETS" <<YAML
apiVersion: v1
kind: Secret
metadata: {name: audits-smoke-mongo, namespace: $NS}
type: Opaque
stringData: {username: "$MONGO_USER", password: "$MONGO_PASS"}
---
apiVersion: v1
kind: Secret
metadata: {name: audits-database-secret, namespace: $NS}
type: Opaque
stringData: {MONGO_URI: "$DB_URI"}
YAML
"${K[@]}" apply -f "$SECRETS" >/dev/null
rm -f "$SECRETS"
unset MONGO_PASS DB_URI

"${K[@]}" apply -f "$ART/manifiestos-smoke.yaml"

log "Esperando readiness (timeout $TIMEOUT)"
"${K[@]}" rollout status deployment/mongo-smoke --timeout "$TIMEOUT" || fail "MongoDB de humo no quedó listo"
"${K[@]}" rollout status deployment/audits-api --timeout "$TIMEOUT" || fail "audits-api no quedó lista en $TIMEOUT"
imagen_pods="$("${K[@]}" get pods -l app=audits-api -o jsonpath='{range .items[*]}{.spec.containers[0].image}{"\n"}{end}' | sort -u)"
[[ "$imagen_pods" == "$IMAGE_REF" ]] || fail "los pods no usan la imagen candidata: $imagen_pods"

log "Preparando esquema desde la imagen (conecta a Mongo con el Secret: descarta un /health falso positivo)"
"${K[@]}" exec deploy/audits-api -- python -m app.schema > "$ART/schema.log" 2>&1 || { cat "$ART/schema.log"; fail "la API no pudo operar sobre MongoDB"; }

DB="$("${K[@]}" get configmap audits-config -o jsonpath='{.data.MONGO_DB}')"
COL="$("${K[@]}" get configmap audits-config -o jsonpath='{.data.MONGO_COLLECTION}')"
mongo_eval() {
  # El usuario/contraseña se expanden DENTRO del pod; no pasan por este proceso.
  "${K[@]}" exec deploy/mongo-smoke -- sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --eval "$0"' "$1"
}
mongo_eval "const c=db.getSiblingDB('$DB').getCollection('$COL'); const i=c.getIndexes().map(x=>x.name); if(!i.includes('idx_evento_unico')) quit(3); print(JSON.stringify({indices:i, documentos:c.countDocuments({})}))" \
  > "$ART/mongo-indices.json" || fail "los índices de Auditorías no existen en Mongo"

log "Verificando HTTP por el Service"
"${K[@]}" port-forward svc/audits-service "$PORT:8001" > "$ART/port-forward.log" 2>&1 &
PF_PID=$!
for _ in $(seq 1 30); do curl -fsS -m 2 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break; sleep 1; done

codigo() { curl -sS -m 10 -o "$ART/ultima-respuesta.json" -w '%{http_code}' "$@" || echo 000; }
[[ "$(codigo "http://127.0.0.1:$PORT/health")" == 200 ]] || fail "/health no respondió 200"
grep -q '"status"' "$ART/ultima-respuesta.json" || fail "/health no devolvió JSON esperado"
c="$(codigo "http://127.0.0.1:$PORT/auditorias")"
[[ "$c" == 401 ]] || fail "GET /auditorias sin credenciales debía ser 401 (seguridad activa) y fue $c"
c="$(codigo -X POST -H 'Content-Type: application/json' -d '{}' "http://127.0.0.1:$PORT/auditorias")"
[[ "$c" == 401 || "$c" == 422 ]] || fail "POST /auditorias sin credenciales devolvió $c"
c="$(codigo -H 'Authorization: Bearer token-inventado-humo' "http://127.0.0.1:$PORT/auditorias")"
[[ "$c" =~ ^(401|403|503)$ ]] || fail "un token no verificable no debe autorizar (respuesta $c)"
[[ "$(codigo "http://127.0.0.1:$PORT/openapi.json")" == 200 ]] && grep -q '"/auditorias"' "$ART/ultima-respuesta.json" || fail "OpenAPI sin /auditorias"
[[ "$(codigo "http://127.0.0.1:$PORT/metrics")" == 200 ]] && grep -q 'http_requests_total' "$ART/ultima-respuesta.json" || fail "/metrics sin http_requests_total"
mongo_eval "print(db.getSiblingDB('$DB').getCollection('$COL').countDocuments({version_esquema: 2}))" > "$ART/eventos-tras-rechazos.txt"
[[ "$(tr -d '[:space:]' < "$ART/eventos-tras-rechazos.txt")" == 0 ]] || fail "una petición sin autenticación persistió datos"

# PENDIENTE (Kevin): con el verificador de tokens y un emisor de prueba, agregar aquí
# POST autenticado -> 201 y GET /auditorias/{id} -> 200 sobre esta misma base.
log "Todas las verificaciones pasaron"

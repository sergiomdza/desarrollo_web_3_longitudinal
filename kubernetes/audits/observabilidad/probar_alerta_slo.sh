#!/usr/bin/env bash
# =============================================================================
# EXTRA de observabilidad: demuestra que la alerta "Auditorías SLO-2: tasa 5xx > 1 %"
# se DISPARA con una falla controlada (MongoDB a 0 réplicas) y se RECUPERA al volver.
# Responsable: Juan Felipe (falla controlada coordinada con Juan Ake).
#
# Uso (desde la raíz del repositorio, en el Kind de PRUEBAS del equipo):
#   bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --confirmar
#
# Requisitos previos:
#   - audits-api desplegado y con autenticación configurada (en el entorno aislado:
#     simuladores/k8s/desplegar.sh --configurar-api-simulacion).
#   - Token de PRUEBA con AUDITORIAS:GET: backend/audits/simuladores/.secretos/tokens-lector.json
#     (lo genera desplegar.sh; nunca se imprime ni se guarda en la evidencia).
#   - Dashboard y reglas importados: bash kubernetes/audits/importar_dashboard_audits.sh
#
# Qué hace y registra (en backend/audits/evidencias/alerta_slo_<fecha UTC>/):
#   0. Verifica contexto kind-*, regla existente y línea base 200 (si no, aborta sin tocar nada).
#   1. Tráfico continuo de lectura autenticada (2 req/s) durante toda la prueba -> trafico.tsv
#   2. Línea base 90 s; consulta el estado de la regla cada 10 s -> estados.tsv
#   3. Falla: kubectl scale statefulset/$MONGO_STS --replicas=0 (el PVC NO se toca).
#   4. Espera pending -> firing (máx. 10 min) y la mantiene 60 s más.
#   5. Recuperación: réplicas originales de Mongo, espera 200 en la API y estado Normal.
#   6. Exporta la regla, la serie Prometheus de la tasa 5xx y el conteo de logs ERROR
#      de Loki en la ventana; escribe resumen.md con las marcas de tiempo.
# Ante Ctrl+C o error, el trap devuelve MongoDB a sus réplicas originales.
# No se configuran receptores: no se envía ninguna notificación a cuentas reales.
#
# Variables: NS, GRAFANA_USER, GRAFANA_PASS, TOKEN_FILE, BASE_S (90), MANTENER_S (60),
#            LIMITE_S (600), MONGO_STS (audits-mongo, StatefulSet de backend/audits/k8s/).
# =============================================================================
set -uo pipefail

NS="${NS:-proyecto-final}"
REPO_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
TOKEN_FILE="${TOKEN_FILE:-$REPO_ROOT/backend/audits/simuladores/.secretos/tokens-lector.json}"
GRAFANA_USER="${GRAFANA_USER:-grafana_admin}"
GRAFANA_PASS="${GRAFANA_PASS:-web3}"
BASE_S="${BASE_S:-90}"
MANTENER_S="${MANTENER_S:-60}"
LIMITE_S="${LIMITE_S:-600}"
MONGO_STS="${MONGO_STS:-audits-mongo}"
REGLA_UID="audits-slo2-5xx"
P_API=18011 P_GRAFANA=13011 P_PROM=19011 P_LOKI=13111

if [[ "${1:-}" != "--confirmar" ]]; then
  sed -n '2,31p' "$0" | sed 's/^# \{0,1\}//'
  echo; echo "Agrega --confirmar para ejecutar (escala MongoDB a 0 réplicas temporalmente)."
  exit 2
fi

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
SALIDA="$REPO_ROOT/backend/audits/evidencias/alerta_slo_$(date -u +%Y%m%dT%H%M%SZ)"
TMP="$(mktemp -d)"
PIDS=()
MONGO_ORIGINAL=""
FALLA_APLICADA=0

log() { printf '[%s] %s\n' "$(ts)" "$*" | tee -a "$SALIDA/bitacora.txt"; }
falla() { log "ERROR: $*"; exit 1; }

restaurar() {
  for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null || true; done
  if [[ "$FALLA_APLICADA" == 1 && -n "$MONGO_ORIGINAL" ]]; then
    log "Restaurando $MONGO_STS a $MONGO_ORIGINAL réplica(s) (trap)"
    kubectl -n "$NS" scale "statefulset/$MONGO_STS" --replicas="$MONGO_ORIGINAL" >/dev/null || true
  fi
  rm -rf "$TMP"
}
trap restaurar EXIT
trap 'exit 130' INT TERM

for cmd in kubectl curl python3; do command -v "$cmd" >/dev/null || { echo "Falta $cmd"; exit 1; }; done
mkdir -p "$SALIDA"

# ------------------------------------------------------------------ 0. seguridad
CONTEXTO="$(kubectl config current-context)"
[[ "$CONTEXTO" == kind-* ]] || falla "El contexto '$CONTEXTO' no es un Kind local: esta prueba solo corre en el entorno aislado"
MONGO_ORIGINAL="$(kubectl -n "$NS" get "statefulset/$MONGO_STS" -o jsonpath='{.spec.replicas}')" \
  || falla "No existe statefulset/$MONGO_STS en $NS"
[[ "$MONGO_ORIGINAL" -ge 1 ]] || falla "MongoDB ya está en 0 réplicas; restaurarlo antes de medir"
[[ -f "$TOKEN_FILE" ]] || falla "No existe $TOKEN_FILE (generarlo con simuladores/k8s/desplegar.sh)"
TOKEN="$(python3 -c 'import json,sys; print(next(iter(json.load(open(sys.argv[1])).values())))' "$TOKEN_FILE")"

tunel() {  # $1=recurso $2=local:remoto $3=url
  kubectl -n "$NS" port-forward "$1" "$2" >"$TMP/pf-${2%%:*}.log" 2>&1 &
  PIDS+=("$!")
  for _ in $(seq 1 40); do curl -s -o /dev/null "$3" && return 0; sleep 1; done
  cat "$TMP/pf-${2%%:*}.log"; falla "No se pudo abrir port-forward a $1"
}
tunel svc/audits-service "$P_API:8001" "http://localhost:$P_API/health"
tunel deploy/grafana "$P_GRAFANA:3000" "http://localhost:$P_GRAFANA/api/health"
tunel deploy/prometheus "$P_PROM:9090" "http://localhost:$P_PROM/-/ready"
tunel deploy/loki "$P_LOKI:3100" "http://localhost:$P_LOKI/ready"

API="http://localhost:$P_API"
GF=(-sS -u "$GRAFANA_USER:$GRAFANA_PASS")

curl "${GF[@]}" -o "$SALIDA/regla.json" -w '%{http_code}' \
  "http://localhost:$P_GRAFANA/api/v1/provisioning/alert-rules/$REGLA_UID" | grep -q 200 \
  || falla "La regla $REGLA_UID no existe: correr kubernetes/audits/importar_dashboard_audits.sh"

base="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$API/auditorias?limit=1")"
[[ "$base" == 200 ]] || falla "Línea base inválida: GET /auditorias respondió $base (esperado 200). 503 = Mongo o autenticación no disponibles; 401/403 = token. No se aplicó ninguna falla."

estado_regla() {
  curl "${GF[@]}" "http://localhost:$P_GRAFANA/api/prometheus/grafana/api/v1/rules" 2>/dev/null | python3 -c '
import json, sys
try:
    grupos = json.load(sys.stdin)["data"]["groups"]
except Exception:
    print("desconocido"); sys.exit()
for g in grupos:
    for r in g.get("rules", []):
        if r.get("uid") == "audits-slo2-5xx" or r.get("name", "").startswith("Auditorías SLO-2"):
            print(r.get("state", "desconocido")); sys.exit()
print("no_encontrada")'
}

{
  echo "# Prueba de alerta SLO-2 (falla controlada: MongoDB a 0 réplicas)"
  echo "contexto=$CONTEXTO namespace=$NS mongo_replicas_originales=$MONGO_ORIGINAL"
  echo "commit=$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null) cambios_sin_commit=$(git -C "$REPO_ROOT" status --porcelain -- backend/audits kubernetes/audits 2>/dev/null | wc -l | tr -d ' ')"
  echo "imagen_api=$(kubectl -n "$NS" get deploy/audits-api -o jsonpath='{.spec.template.spec.containers[0].image}')"
  echo "replicas_api=$(kubectl -n "$NS" get deploy/audits-api -o jsonpath='{.status.readyReplicas}')"
} > "$SALIDA/entorno.txt"

# ------------------------------------------------------------------ 1. tráfico
printf 'timestamp\tstatus\n' > "$SALIDA/trafico.tsv"
(
  while true; do
    for q in "limit=5" "modulo=usuarios&limit=5" "modulo=prestamos&accion=aprobar&limit=5" "modulo=productos&limit=10"; do
      c="$(curl -s -o /dev/null -m 8 -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$API/auditorias?$q")"
      printf '%s\t%s\n' "$(ts)" "$c" >> "$SALIDA/trafico.tsv"
      sleep 0.5
    done
  done
) &
PIDS+=("$!")

printf 'timestamp\tfase\testado_regla\n' > "$SALIDA/estados.tsv"
T_PENDING="" T_FIRING="" T_NORMAL=""
observar() {  # $1=fase $2=estado_objetivo $3=límite_s ; devuelve 0 si llegó al estado
  local inicio; inicio=$(date +%s)
  while (( $(date +%s) - inicio < $3 )); do
    local e; e="$(estado_regla)"
    printf '%s\t%s\t%s\n' "$(ts)" "$1" "$e" >> "$SALIDA/estados.tsv"
    [[ "$e" == pending && -z "$T_PENDING" ]] && T_PENDING="$(ts)" && log "Regla en PENDING"
    [[ "$e" == firing && -z "$T_FIRING" ]] && T_FIRING="$(ts)" && log "Regla en FIRING"
    [[ -n "$2" && "$e" == "$2" ]] && return 0
    sleep 10
  done
  return 1
}

T_INICIO="$(ts)"
log "Línea base ${BASE_S}s (estado esperado: inactive)"
observar base "" "$BASE_S"
[[ -z "$T_FIRING" ]] || falla "La regla ya estaba en firing antes de la falla; la prueba no sería concluyente"

# ------------------------------------------------------------------ 2. falla
T_FALLA="$(ts)"
log "FALLA: kubectl scale statefulset/$MONGO_STS --replicas=0 (el PVC se conserva)"
FALLA_APLICADA=1
kubectl -n "$NS" scale "statefulset/$MONGO_STS" --replicas=0 >/dev/null || falla "No se pudo escalar Mongo"
if observar falla firing "$LIMITE_S"; then
  log "Manteniendo la falla ${MANTENER_S}s más con la alerta disparada"
  observar firing "" "$MANTENER_S"
else
  log "La regla NO llegó a firing en ${LIMITE_S}s"
fi

# ------------------------------------------------------------------ 3. recuperación
T_RECUPERACION="$(ts)"
log "RECUPERACIÓN: $MONGO_STS a $MONGO_ORIGINAL réplica(s)"
kubectl -n "$NS" scale "statefulset/$MONGO_STS" --replicas="$MONGO_ORIGINAL" >/dev/null
FALLA_APLICADA=0
kubectl -n "$NS" rollout status "statefulset/$MONGO_STS" --timeout=300s | tee -a "$SALIDA/bitacora.txt"
T_API_OK=""
for _ in $(seq 1 60); do
  [[ "$(curl -s -o /dev/null -m 8 -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$API/auditorias?limit=1")" == 200 ]] && { T_API_OK="$(ts)"; break; }
  sleep 5
done
log "API de nuevo en 200: ${T_API_OK:-NO en 5 min}"
if observar recuperacion inactive "$LIMITE_S"; then T_NORMAL="$(ts)"; log "Regla de vuelta en Normal (inactive)"; fi
T_FIN="$(ts)"

# ------------------------------------------------------------------ 4. exportar
log "Exportando series y conteos de la ventana"
curl -sS "http://localhost:$P_PROM/api/v1/query_range" \
  --data-urlencode 'query=(sum(rate(http_requests_total{app="audits-api",status=~"5.."}[2m])) or vector(0)) / sum(rate(http_requests_total{app="audits-api"}[2m]))' \
  --data-urlencode "start=$T_INICIO" --data-urlencode "end=$T_FIN" --data-urlencode "step=15" > "$SALIDA/serie_tasa_5xx.json"
curl -sS "http://localhost:$P_PROM/api/v1/query_range" \
  --data-urlencode 'query=sum by (operacion, tipo_error) (increase(auditorias_mongo_errores_total{app="audits-api"}[1m]))' \
  --data-urlencode "start=$T_INICIO" --data-urlencode "end=$T_FIN" --data-urlencode "step=30" > "$SALIDA/serie_errores_mongo.json"
curl -sS -G "http://localhost:$P_LOKI/loki/api/v1/query_range" \
  --data-urlencode 'query=sum by (tipo_error) (count_over_time({app="audits-api"} | json | level="ERROR" [1m]))' \
  --data-urlencode "start=$T_INICIO" --data-urlencode "end=$T_FIN" --data-urlencode "step=60" > "$SALIDA/loki_errores_por_minuto.json"
curl -sS -G "http://localhost:$P_LOKI/loki/api/v1/query_range" \
  --data-urlencode 'query={app="audits-api"} | json | level="ERROR" | line_format "{{.timestamp}} {{.message}} destino={{.destino}} operacion={{.operacion}} tipo_error={{.tipo_error}} request_id={{.request_id}}"' \
  --data-urlencode "start=$T_FALLA" --data-urlencode "end=$T_RECUPERACION" --data-urlencode "limit=20" > "$SALIDA/loki_muestra_errores.json"

python3 - "$SALIDA" <<PY
import collections, csv, json, sys
d = sys.argv[1]
filas = list(csv.DictReader(open(f"{d}/trafico.tsv"), delimiter="\t"))
def resumen(desde, hasta):
    c = collections.Counter(f["status"] for f in filas if desde <= f["timestamp"] < hasta)
    return ", ".join(f"{k}: {v}" for k, v in sorted(c.items())) or "sin peticiones"
fases = [("Línea base", "$T_INICIO", "$T_FALLA"), ("Mongo caído", "$T_FALLA", "$T_RECUPERACION"),
         ("Recuperación", "$T_RECUPERACION", "$T_FIN~")]
pasa = bool("$T_FIRING") and bool("$T_NORMAL")
with open(f"{d}/resumen.md", "w") as f:
    f.write(f"""# Alerta SLO-2: disparo y recuperación bajo falla controlada

Resultado: **{'DEMOSTRADO' if pasa else 'NO DEMOSTRADO (revisar estados.tsv y bitacora.txt)'}**

| Momento | UTC |
|---|---|
| Inicio línea base | $T_INICIO |
| Falla aplicada (mongo -> 0) | $T_FALLA |
| Regla en pending | ${T_PENDING:-—} |
| Regla en firing | ${T_FIRING:-no ocurrió} |
| Recuperación aplicada | $T_RECUPERACION |
| API de nuevo en 200 | ${T_API_OK:-no ocurrió} |
| Regla de vuelta en Normal | ${T_NORMAL:-no ocurrió} |

Regla: \`audits-slo2-5xx\` — condición tasa 5xx (ventana 2 m) > 1 % durante 2 m; evaluación
cada 30 s; recuperación por debajo de 0.5 %; sin datos = OK (lo cubre audits-sin-replicas).

Respuestas del tráfico de lectura autenticado (2 req/s):

| Fase | Códigos |
|---|---|
""")
    for nombre, a, b in fases:
        f.write(f"| {nombre} | {resumen(a, b)} |\n")
    f.write("""
Archivos: entorno.txt, bitacora.txt, trafico.tsv, estados.tsv, regla.json,
serie_tasa_5xx.json, serie_errores_mongo.json, loki_errores_por_minuto.json, loki_muestra_errores.json.

Capturas que deben acompañar esta carpeta (tomarlas con el rango de tiempo de arriba):
Grafana > Alerting > Alert rules (historial de estado de la regla), panel "SLO-2 · Tasa 5xx vs umbral"
y Loki con {app="audits-api"} | json | level="ERROR".
""")
print(open(f"{d}/resumen.md").read())
PY
grep -rqF -- "$TOKEN" "$SALIDA" && falla "El token apareció en la evidencia; revisar antes de compartir"
log "Evidencia en: ${SALIDA#"$REPO_ROOT"/}"

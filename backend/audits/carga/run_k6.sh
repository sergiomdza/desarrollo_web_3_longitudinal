#!/usr/bin/env bash
# Ejecuta k6 y guarda resultados comparables en carga/resultados/<fecha>-<perfil>/.
#
#   MODO=cluster PERFIL=base CREDENCIALES_FILE=credenciales.json bash backend/audits/carga/run_k6.sh
#
# MODO=cluster (recomendado para medir): k6 corre en un pod del cluster y llama al
#   Service por DNS; no mide el port-forward. Requiere kubectl con el contexto del Kind.
# MODO=local: k6 instalado o, si falta, la imagen grafana/k6 en Docker. Útil para
#   humo/semilla vía port-forward (desde Docker usar BASE_URL=http://host.docker.internal:PUERTO).
#
# Todas las rutas son relativas a este directorio; no depende de la máquina de nadie.
set -euo pipefail

CARGA_DIR="$(cd "$(dirname "$0")" && pwd)"
K6_IMAGE="${K6_IMAGE:-grafana/k6:2.4.0}"
MODO="${MODO:-cluster}"
PERFIL="${PERFIL:-humo}"
ID="${RESULTADO_ID:-$(date -u +%Y%m%dT%H%M%SZ)-$PERFIL}"
REL="resultados/$ID"
OUT="$CARGA_DIR/$REL"
AUDITS_NAMESPACE="${AUDITS_NAMESPACE:-proyecto-final}"
KCTX=(); [[ -n "${KUBE_CONTEXT:-}" ]] && KCTX=(--context "$KUBE_CONTEXT")
mkdir -p "$OUT"

if [[ "$MODO" == "cluster" ]]; then
  BASE_URL="${BASE_URL:-http://audits-service.$AUDITS_NAMESPACE.svc.cluster.local:8001}"
fi
: "${BASE_URL:?Definir BASE_URL}"
export BASE_URL PERFIL

# Solo variables de configuración (nunca tokens) viajan como -e.
VARS=(PERFIL BASE_URL TASA CALENTAMIENTO RAMPA SOSTENIDA MEZCLA MEZCLA_LECTURA VUS_MAX
      TASA_INICIAL PASO TASA_MAXIMA RAMPA_ESCALON ESCALON TASA_CONTINUA DURACION
      SEMILLA_TOTAL SEMILLA_VUS SEMILLAS_SETUP IDS_EXISTENTES MAX_REINTENTOS
      TIMEOUT_PETICION PERMITIR_SLO_PROPUESTO SLO_FILE SETUP_TIMEOUT)
ARGS=(-e "RESULTADOS_DIR=$REL")
for v in "${VARS[@]}"; do [[ -n "${!v:-}" ]] && ARGS+=(-e "$v=${!v}"); done
CRED_SRC="${CREDENCIALES_FILE:-}"
if [[ -n "$CRED_SRC" ]]; then
  [[ "$CRED_SRC" = /* ]] || CRED_SRC="$PWD/$CRED_SRC"
  [[ -f "$CRED_SRC" ]] || { echo "No existe CREDENCIALES_FILE=$CRED_SRC" >&2; exit 2; }
fi

# Entorno observado, para comparar corridas. Solo lectura.
{
  echo "fecha_utc: $(date -u +%FT%TZ)"
  echo "perfil: $PERFIL  modo: $MODO  base_url: $BASE_URL  k6: $K6_IMAGE"
  echo "commit_repo: $(git -C "$CARGA_DIR" rev-parse HEAD 2>/dev/null || echo desconocido)"
  echo "host: $(uname -srm)"
  echo "cpus_host: $(getconf _NPROCESSORS_ONLN 2>/dev/null || echo ?)"
  command -v docker >/dev/null && docker info --format 'docker: {{.ServerVersion}} cpus={{.NCPU}} mem_bytes={{.MemTotal}} os={{.OperatingSystem}}' 2>/dev/null || true
  if command -v kubectl >/dev/null; then
    echo "--- nodos"; kubectl ${KCTX[@]+"${KCTX[@]}"} get nodes -o wide 2>&1 || true
    echo "--- audits-api (imagen, réplicas, recursos)"
    kubectl ${KCTX[@]+"${KCTX[@]}"} -n "$AUDITS_NAMESPACE" get deploy audits-api -o jsonpath='{.spec.replicas} réplicas; {range .spec.template.spec.containers[*]}{.image} {.resources}{"\n"}{end}' 2>&1 || true
    kubectl ${KCTX[@]+"${KCTX[@]}"} -n "$AUDITS_NAMESPACE" get hpa 2>&1 || true
    kubectl ${KCTX[@]+"${KCTX[@]}"} -n "$AUDITS_NAMESPACE" top pods 2>&1 || true
  fi
} > "$OUT/entorno.txt"

estado=0
case "$MODO" in
  local)
    if command -v k6 >/dev/null; then
      [[ -n "$CRED_SRC" ]] && ARGS+=(-e "CREDENCIALES_FILE=$CRED_SRC")
      (cd "$CARGA_DIR" && k6 run "${ARGS[@]}" --out "csv=$REL/crudo.csv.gz" k6/auditorias.js) || estado=$?
    else
      DOCKER=(docker run --rm -i -u "$(id -u):$(id -g)" -v "$CARGA_DIR:/carga" -w /carga)
      if [[ -n "$CRED_SRC" ]]; then
        DOCKER+=(-v "$CRED_SRC:/secretos/credenciales.json:ro"); ARGS+=(-e "CREDENCIALES_FILE=/secretos/credenciales.json")
      fi
      "${DOCKER[@]}" "$K6_IMAGE" run "${ARGS[@]}" --out "csv=$REL/crudo.csv.gz" k6/auditorias.js || estado=$?
    fi
    ;;
  cluster)
    K=(kubectl ${KCTX[@]+"${KCTX[@]}"} -n "${K6_NAMESPACE:-$AUDITS_NAMESPACE}")
    POD="k6-audits-$(date +%s)"
    trap '"${K[@]}" delete pod "$POD" --ignore-not-found --wait=false >/dev/null 2>&1 || true' EXIT
    "${K[@]}" run "$POD" --image "$K6_IMAGE" --restart=Never --labels app=k6-audits \
      --overrides '{"spec":{"containers":[{"name":"'"$POD"'","image":"'"$K6_IMAGE"'","command":["sleep","86400"],"resources":{"requests":{"cpu":"500m","memory":"256Mi"},"limits":{"memory":"1Gi"}}}]}}' >/dev/null
    "${K[@]}" wait --for=condition=Ready "pod/$POD" --timeout=180s >/dev/null
    "${K[@]}" exec "$POD" -- mkdir -p /home/k6/carga/resultados
    tar -C "$CARGA_DIR" -cf - k6 slo | "${K[@]}" exec -i "$POD" -- tar -C /home/k6/carga -xf -
    if [[ -n "$CRED_SRC" ]]; then
      # kubectl exec -i puede perder stdin si el flujo aún no está listo (archivo vacío
      # → "Unexpected end of JSON input"). Se compara el tamaño y se reintenta.
      esperado=$(wc -c < "$CRED_SRC" | tr -d ' ')
      for intento in 1 2 3 4 5; do
        "${K[@]}" exec -i "$POD" -- sh -c 'umask 077; cat > /home/k6/credenciales.json' < "$CRED_SRC"
        copiado=$("${K[@]}" exec "$POD" -- sh -c 'wc -c < /home/k6/credenciales.json' | tr -d ' \r')
        [[ "$copiado" == "$esperado" ]] && break
        echo "Copia de credenciales incompleta ($copiado/$esperado bytes), intento $intento" >&2
        [[ "$intento" == 5 ]] && { echo "No se pudieron copiar las credenciales al pod" >&2; exit 2; }
        sleep 2
      done
      ARGS+=(-e "CREDENCIALES_FILE=/home/k6/credenciales.json")
    fi
    "${K[@]}" exec "$POD" -- sh -c 'cd /home/k6/carga && mkdir -p "$0" && exec k6 run "$@"' "$REL" "${ARGS[@]}" --out "csv=$REL/crudo.csv.gz" k6/auditorias.js || estado=$?
    "${K[@]}" exec "$POD" -- tar -C /home/k6/carga -cf - "$REL" | tar -C "$CARGA_DIR" -xf - || true
    ;;
  *) echo "MODO debe ser cluster o local" >&2; exit 2 ;;
esac

echo "Resultados: carga/$REL (resumen.md, resumen.json, k6-summary.json, crudo.csv.gz, entorno.txt); exit k6=$estado"
exit "$estado"

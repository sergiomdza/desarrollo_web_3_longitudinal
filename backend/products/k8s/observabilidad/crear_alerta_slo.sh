#!/usr/bin/env bash
# Crea (o actualiza) en Grafana la alerta del SLO de errores 5xx de
# Categorías & Ubicaciones, definida en grafana_alerta_slo.json.
#
#   Condición: más del 1 % de las respuestas son 5xx (ventana de 1 min)
#              durante 2 minutos seguidos. Se evalúa cada 30 s.
#
# Uso:
#   ./crear_alerta_slo.sh
#     -> abre un port-forward a service/grafana-service (namespace proyecto-final)
#        y toma usuario y contraseña del Secret grafana-secret.
#   GRAFANA_URL=http://localhost:3000 GRAFANA_USER=... GRAFANA_PASSWORD=... ./crear_alerta_slo.sh
#     -> usa un Grafana que ya esté accesible.
#
# Es idempotente: se puede correr varias veces.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NS="${NS:-proyecto-final}"
CARPETA_UID="equipo-2"
CARPETA_TITULO="Equipo 2 · Categorías & Ubicaciones"
GRUPO="categorias-ubicaciones-slo"
INTERVALO_SEGUNDOS=30

if [[ -z "${GRAFANA_URL:-}" ]]; then
  PUERTO="${GRAFANA_LOCAL_PORT:-3300}"
  kubectl -n "$NS" port-forward service/grafana-service "${PUERTO}:3000" >/dev/null 2>&1 &
  PF_PID=$!
  trap 'kill "$PF_PID" 2>/dev/null || true' EXIT
  GRAFANA_URL="http://localhost:${PUERTO}"
  GRAFANA_USER="${GRAFANA_USER:-$(kubectl -n "$NS" get secret grafana-secret -o jsonpath='{.data.GRAFANA_USERNAME}' | base64 --decode)}"
  GRAFANA_PASSWORD="${GRAFANA_PASSWORD:-$(kubectl -n "$NS" get secret grafana-secret -o jsonpath='{.data.GRAFANA_PASSWORD}' | base64 --decode)}"
fi

echo "==> Esperando a Grafana en ${GRAFANA_URL}..."
for _ in $(seq 1 30); do
  curl -sf "${GRAFANA_URL}/api/health" >/dev/null && break
  sleep 1
done

api() {  # api MÉTODO RUTA [BODY]  -> imprime el cuerpo; el código HTTP queda en la última línea
  curl -s -u "${GRAFANA_USER}:${GRAFANA_PASSWORD}" -X "$1" "${GRAFANA_URL}$2" \
    -H 'Content-Type: application/json' -H 'X-Disable-Provenance: true' \
    ${3:+--data-binary "$3"} -w '\n%{http_code}'
}

codigo() { tail -n1 <<<"$1"; }
cuerpo() { sed '$d' <<<"$1"; }

echo "==> Buscando el datasource de Prometheus..."
R="$(api GET /api/datasources)"
[[ "$(codigo "$R")" == 200 ]] || { echo "❌ No se pudo leer los datasources: $(cuerpo "$R")"; exit 1; }
DS_UID="$(cuerpo "$R" | python3 -c 'import json,sys; print(next(d["uid"] for d in json.load(sys.stdin) if d["type"] == "prometheus"))')"
echo "    uid: ${DS_UID}"

echo "==> Carpeta '${CARPETA_TITULO}'..."
R="$(api GET "/api/folders/${CARPETA_UID}")"
if [[ "$(codigo "$R")" != 200 ]]; then
  R="$(api POST /api/folders "{\"uid\": \"${CARPETA_UID}\", \"title\": \"${CARPETA_TITULO}\"}")"
  [[ "$(codigo "$R")" == 200 ]] || { echo "❌ No se pudo crear la carpeta: $(cuerpo "$R")"; exit 1; }
fi

REGLA="$(sed "s/\${DS_PROMETHEUS}/${DS_UID}/" "${DIR}/grafana_alerta_slo.json")"
REGLA_UID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["uid"])' <<<"$REGLA")"

echo "==> Regla de alerta ${REGLA_UID}..."
R="$(api GET "/api/v1/provisioning/alert-rules/${REGLA_UID}")"
if [[ "$(codigo "$R")" == 200 ]]; then
  R="$(api PUT "/api/v1/provisioning/alert-rules/${REGLA_UID}" "$REGLA")"
else
  R="$(api POST /api/v1/provisioning/alert-rules "$REGLA")"
fi
[[ "$(codigo "$R")" =~ ^20[01]$ ]] || { echo "❌ Grafana rechazó la regla: $(cuerpo "$R")"; exit 1; }

echo "==> Intervalo de evaluación del grupo: ${INTERVALO_SEGUNDOS}s..."
R="$(api GET "/api/v1/provisioning/folder/${CARPETA_UID}/rule-groups/${GRUPO}")"
GRUPO_JSON="$(cuerpo "$R" | python3 -c "import json,sys; g=json.load(sys.stdin); g['interval']=${INTERVALO_SEGUNDOS}; print(json.dumps(g))")"
R="$(api PUT "/api/v1/provisioning/folder/${CARPETA_UID}/rule-groups/${GRUPO}" "$GRUPO_JSON")"
[[ "$(codigo "$R")" == 200 ]] || { echo "❌ No se pudo poner el intervalo: $(cuerpo "$R")"; exit 1; }

cat <<MSG

✅ Alerta lista: Grafana -> Alerting -> Alert rules -> ${CARPETA_TITULO}.

Para verla dispararse (prueba con dependencia caída):
  kubectl scale deployment/audits-api -n ${NS} --replicas=0
  # genera escrituras (prueba de carga o POST /activos): responden 503
  # ~2-3 min después la alerta pasa Normal -> Pending -> Firing
  kubectl scale deployment/audits-api -n ${NS} --replicas=1
MSG

#!/usr/bin/env bash
# Crea o actualiza en Grafana el dashboard y las alertas de Reportes. Se puede repetir.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

k() { kubectl --context "kind-${CLUSTER:-web3}" -n proyecto-final "$@"; }
secreto() { k get secret grafana-secret -o "jsonpath={.data.$1}" | base64 --decode; }

PUERTO="${PUERTO:-13003}"
URL="http://localhost:$PUERTO"
# kubectl directo y no k(): así $! es el proceso del túnel y se puede cerrar al salir.
kubectl --context "kind-${CLUSTER:-web3}" -n proyecto-final port-forward svc/grafana-service "$PUERTO:3000" >/dev/null &
TUNEL=$!
trap 'kill "$TUNEL" 2>/dev/null || true' EXIT
curl -s -o /dev/null --retry 40 --retry-delay 1 --retry-all-errors "$URL/api/health"

api() { # api MÉTODO RUTA [cuerpo por stdin]; devuelve error si el HTTP no es 2xx
  curl -sS --fail-with-body -u "$(secreto GRAFANA_USERNAME):$(secreto GRAFANA_PASSWORD)" \
    -H 'Content-Type: application/json' -H 'X-Disable-Provenance: true' -X "$1" "$URL$2" "${@:3}"
}

PROM="$(api GET /api/datasources/name/Prometheus | python3 -c 'import json,sys; print(json.load(sys.stdin)["uid"])')"

api GET /api/folders/equipo-3 >/dev/null 2>&1 ||
  api POST /api/folders -d '{"uid":"equipo-3","title":"Equipo 3 · Reportes y Analítica"}' >/dev/null

python3 - "$PROM" <<'PY' | api POST /api/dashboards/db --data-binary @- >/dev/null
import json, sys
tablero = json.loads(open("dashboard.json", encoding="utf-8").read().replace("${DS_PROMETHEUS}", sys.argv[1]))
print(json.dumps({"dashboard": tablero, "folderUid": "equipo-3", "overwrite": True}))
PY
echo "Dashboard importado: /d/reportes-analitica"

# PUT reemplaza el grupo completo, por eso se puede repetir.
sed "s/\${DS_PROMETHEUS}/$PROM/g" alertas.json |
  api PUT /api/v1/provisioning/folder/equipo-3/rule-groups/reportes-slo --data-binary @- >/dev/null
echo "Alertas importadas: grupo reportes-slo"

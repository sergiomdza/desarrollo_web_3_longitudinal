#!/usr/bin/env bash
# =============================================================================
# Importa en el Grafana compartido el dashboard y las alertas EXCLUSIVOS de Auditorías.
# Responsable: Juan Felipe. Idempotente: se puede correr las veces que haga falta.
#
# Uso (desde la raíz del repositorio):
#   bash kubernetes/audits/importar_dashboard_audits.sh
#
# Qué hace:
#   1. Espera a Grafana, Prometheus y audits-api; aplica el Service headless audits-metrics.
#   2. Importa kubernetes/audits/grafana/audits-dashboard.json (uid audits-api).
#   3. Crea la carpeta "Auditorías (equipo 1)" y las reglas de
#      kubernetes/audits/grafana/alertas/audits-slo-reglas.json, resolviendo el UID real
#      del datasource "Prometheus" de esta instalación (no se fija ningún ID).
#   4. Verifica que Prometheus vea los targets app=audits-api.
#
# No genera tráfico (el tráfico del Proyecto 2 usaba el CRUD anterior sin autenticación).
# Para datos: simuladores (docs/integracion.md) o k6 (carga/README.md).
# No configura receptores de notificación: el estado de la alerta se ve en
# Grafana > Alerting > Alert rules. No envía nada a cuentas reales.
#
# Variables: NS, MONITORING_NS, GRAFANA_USER, GRAFANA_PASS, GRAFANA_PORT, PROM_PORT,
#            PROMETHEUS_DS (nombre del datasource, por defecto "Prometheus").
# =============================================================================
set -uo pipefail

NS="${NS:-proyecto-final}"
MONITORING_NS="${MONITORING_NS:-$NS}"
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DASHBOARD="$REPO_ROOT/kubernetes/audits/grafana/audits-dashboard.json"
REGLAS="$REPO_ROOT/kubernetes/audits/grafana/alertas/audits-slo-reglas.json"
GRAFANA_USER="${GRAFANA_USER:-grafana_admin}"
GRAFANA_PASS="${GRAFANA_PASS:-web3}"
GRAFANA_PORT="${GRAFANA_PORT:-13000}"
PROM_PORT="${PROM_PORT:-19090}"
PROMETHEUS_DS="${PROMETHEUS_DS:-Prometheus}"
LOG_DIR="$(mktemp -d)"
PF_PIDS=()

cleanup() { for p in "${PF_PIDS[@]:-}"; do kill "$p" 2>/dev/null || true; done; rm -rf "$LOG_DIR"; }
trap cleanup EXIT

paso() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
falla() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*"; exit 1; }

for cmd in kubectl curl python3; do
  command -v "$cmd" >/dev/null || falla "Falta '$cmd' en el PATH"
done

# Abre un port-forward y espera a que responda. $1=nombre $2=recurso $3=local:remoto $4=url $5=namespace
abrir_tunel() {
  local nombre="$1" recurso="$2" puertos="$3" url="$4" log="$LOG_DIR/$1.log"
  kubectl -n "${5:-$NS}" port-forward "$recurso" "$puertos" >"$log" 2>&1 &
  local pid=$!
  PF_PIDS+=("$pid")
  for _ in $(seq 1 40); do
    kill -0 "$pid" 2>/dev/null || { cat "$log"; falla "El túnel $nombre terminó; revisa si el puerto está ocupado"; }
    curl -s -o /dev/null "$url" && { echo "Túnel $nombre listo ($url)"; return 0; }
    sleep 1
  done
  cat "$log"; falla "No se pudo abrir el túnel a $nombre"
}

grafana() {  # $1=método $2=ruta [$3=archivo con cuerpo JSON]
  local args=(-sS -u "$GRAFANA_USER:$GRAFANA_PASS" -H 'Content-Type: application/json'
              -H 'X-Disable-Provenance: true' -X "$1" "http://localhost:$GRAFANA_PORT$2"
              -w '\n%{http_code}')
  [[ $# -ge 3 ]] && args+=(--data-binary "@$3")
  curl "${args[@]}"
}
codigo() { tail -n1 <<<"$1"; }
cuerpo() { sed '$d' <<<"$1"; }

paso "Esperando a que los pods estén listos"
kubectl -n "$MONITORING_NS" wait --for=condition=Ready pod -l app=grafana --timeout=180s || falla "Grafana no quedó Ready"
kubectl -n "$MONITORING_NS" wait --for=condition=Ready pod -l app=prometheus --timeout=180s || falla "Prometheus no quedó Ready"
kubectl -n "$NS" wait --for=condition=Ready pod -l app=audits-api --timeout=180s || falla "audits-api no quedó Ready"

paso "Asegurando el Service de métricas por réplica (audits-metrics)"
kubectl apply -f "$REPO_ROOT/kubernetes/audits/metrics_service.yaml" || falla "No se pudo aplicar audits-metrics"

paso "Abriendo port-forwards temporales"
abrir_tunel grafana    deploy/grafana    "$GRAFANA_PORT:3000" "http://localhost:$GRAFANA_PORT/api/health" "$MONITORING_NS"
abrir_tunel prometheus deploy/prometheus "$PROM_PORT:9090"    "http://localhost:$PROM_PORT/-/ready"     "$MONITORING_NS"

paso "Importando dashboard (uid audits-api)"
python3 - "$DASHBOARD" "$LOG_DIR/dashboard.json" <<'PY'
import json, sys
json.dump({"dashboard": json.load(open(sys.argv[1])), "overwrite": True,
           "message": "importar_dashboard_audits.sh"}, open(sys.argv[2], "w"))
PY
r="$(grafana POST /api/dashboards/db "$LOG_DIR/dashboard.json")"
[[ "$(codigo "$r")" == 200 ]] || { cuerpo "$r"; falla "Grafana no aceptó el dashboard"; }
cuerpo "$r"

paso "Resolviendo el UID del datasource '$PROMETHEUS_DS'"
r="$(grafana GET "/api/datasources/name/$PROMETHEUS_DS")"
[[ "$(codigo "$r")" == 200 ]] || { cuerpo "$r"; falla "No existe el datasource '$PROMETHEUS_DS' (ver monitoring_tools.yaml)"; }
PROM_UID="$(cuerpo "$r" | python3 -c 'import json,sys; print(json.load(sys.stdin)["uid"])')"
echo "UID: $PROM_UID"

paso "Carpeta y reglas de alerta"
python3 - "$REGLAS" "$PROM_UID" "$LOG_DIR" <<'PY'
import json, sys
spec = json.load(open(sys.argv[1]))
texto = json.dumps(spec).replace("__PROMETHEUS_UID__", sys.argv[2])
spec = json.loads(texto)
json.dump({"uid": spec["carpeta"]["uid"], "title": spec["carpeta"]["title"]}, open(f"{sys.argv[3]}/carpeta.json", "w"))
for regla in spec["reglas"]:
    json.dump(regla, open(f"{sys.argv[3]}/regla-{regla['uid']}.json", "w"), ensure_ascii=False)
with open(f"{sys.argv[3]}/reglas.txt", "w") as f:
    f.write("\n".join(r["uid"] for r in spec["reglas"]) + "\n")
json.dump({"title": spec["grupo"]["nombre"], "interval": spec["grupo"]["intervalo_s"],
           "rules": spec["reglas"]}, open(f"{sys.argv[3]}/grupo.json", "w"), ensure_ascii=False)
print(spec["carpeta"]["uid"], spec["grupo"]["nombre"])
PY
read -r CARPETA GRUPO < <(python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); print(s["carpeta"]["uid"], s["grupo"]["nombre"])' "$REGLAS")
r="$(grafana GET "/api/folders/$CARPETA")"
if [[ "$(codigo "$r")" != 200 ]]; then
  r="$(grafana POST /api/folders "$LOG_DIR/carpeta.json")"
  [[ "$(codigo "$r")" == 200 ]] || { cuerpo "$r"; falla "No se pudo crear la carpeta $CARPETA"; }
fi
while read -r uid; do
  [[ -n "$uid" ]] || continue
  if [[ "$(codigo "$(grafana GET "/api/v1/provisioning/alert-rules/$uid")")" == 200 ]]; then
    r="$(grafana PUT "/api/v1/provisioning/alert-rules/$uid" "$LOG_DIR/regla-$uid.json")"
  else
    r="$(grafana POST /api/v1/provisioning/alert-rules "$LOG_DIR/regla-$uid.json")"
  fi
  [[ "$(codigo "$r")" =~ ^20[01]$ ]] || { cuerpo "$r"; falla "Grafana rechazó la regla $uid"; }
  echo "Regla $uid: OK"
done < "$LOG_DIR/reglas.txt"
# El intervalo de evaluación pertenece al grupo (30 s).
r="$(grafana PUT "/api/v1/provisioning/folder/$CARPETA/rule-groups/$GRUPO" "$LOG_DIR/grupo.json")"
[[ "$(codigo "$r")" == 200 ]] || { cuerpo "$r"; falla "No se pudo fijar el intervalo del grupo $GRUPO"; }

paso "Verificando targets en Prometheus"
curl -sS "http://localhost:$PROM_PORT/api/v1/query" --data-urlencode 'query=up{app="audits-api"}' \
  | python3 -c '
import json, sys
r = json.load(sys.stdin)["data"]["result"]
for s in r:
    print(f"  {s[\"metric\"].get(\"instance\")}: up={s[\"value\"][1]}")
if not r:
    print("  Ningún target app=audits-api todavía (espera 15-30 s al refresh de DNS).")'

paso "Listo"
cat <<EOF
Abrir Grafana en otra terminal (dejar corriendo):
  kubectl -n $MONITORING_NS port-forward deploy/grafana 3000:3000
  -> http://localhost:3000/d/audits-api      (dashboard)
  -> http://localhost:3000/alerting/list     (carpeta "Auditorías (equipo 1)")
Prueba de la alerta con falla controlada: bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --help
EOF

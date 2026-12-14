#!/usr/bin/env bash
# =============================================================================
# Corre la prueba de carga de k6 contra el módulo desplegado en kind.
#
# Uso (desde cualquier carpeta):
#   bash backend/products/carga/correr_carga.sh humo     # 30 s, 1 VU: ¿funciona?
#   bash backend/products/carga/correr_carga.sh carga    # la prueba con los SLOs (~8.5 min)
#   bash backend/products/carga/correr_carga.sh estres   # 20 -> 120 VUs (~13 min)
#   VUS=40 bash backend/products/carga/correr_carga.sh carga   # otra cantidad de VUs
#
# Qué hace:
#   1. Abre port-forward al API (localhost:8000) y a Usuarios (localhost:8001).
#   2. Si encuentra Prometheus en el cluster, le manda las métricas de k6
#      (remote write) para verlas en Grafana junto con las del servicio.
#   3. Mientras corre k6, guarda `kubectl top pods` cada 15 s.
#   4. Deja todo en carga/resultados/<modo>-<fecha>/:
#        k6.txt         lo que imprime k6 (el resumen va al final)
#        resumen.json   el resumen en JSON (--summary-export)
#        top_pods.txt   CPU y memoria de los pods durante la prueba
#
# Requisitos: kubectl apuntando al cluster kind, k6 instalado (brew install k6)
# y metrics-server para kubectl top (lo instala Alejandro García).
# =============================================================================
set -euo pipefail

MODO="${1:-carga}"
NS="${NS:-proyecto-final}"
API_SVC="${API_SVC:-categorias-ubicaciones-service}"
USERS_SVC="${USERS_SVC:-users-service}"
PUERTO_API="${PUERTO_API:-8000}"
PUERTO_USERS="${PUERTO_USERS:-8001}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "$MODO" in
  humo | carga | estres | auditoria_caida) ;;
  *) echo "Uso: bash $0 humo|carga|estres"; exit 1 ;;
esac

command -v kubectl >/dev/null || { echo "Falta kubectl"; exit 1; }
command -v k6 >/dev/null || { echo "Falta k6: brew install k6 (Mac) o https://grafana.com/docs/k6/latest/set-up/install-k6/"; exit 1; }

SALIDA="${SALIDA:-$DIR/resultados/$MODO-$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$SALIDA"

PIDS=()
limpiar() {
  # ${X[@]+"${X[@]}"}: el bash 3.2 de macOS falla con arreglos vacíos y set -u
  for pid in ${PIDS[@]+"${PIDS[@]}"}; do kill "$pid" 2>/dev/null || true; done
}
trap limpiar EXIT

echo "==> Revisando que el API y Usuarios estén arriba en $NS..."
kubectl -n "$NS" get svc "$API_SVC" "$USERS_SVC" >/dev/null

echo "==> Port-forward: API -> localhost:$PUERTO_API, Usuarios -> localhost:$PUERTO_USERS"
kubectl -n "$NS" port-forward "svc/$API_SVC" "$PUERTO_API:8000" >/dev/null 2>&1 &
PIDS+=($!)
kubectl -n "$NS" port-forward "svc/$USERS_SVC" "$PUERTO_USERS:8000" >/dev/null 2>&1 &
PIDS+=($!)

for _ in $(seq 1 30); do
  if curl -fsS "http://localhost:$PUERTO_API/health" >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -fsS "http://localhost:$PUERTO_API/health" || { echo "El API no responde en localhost:$PUERTO_API"; exit 1; }
echo

# Prometheus es opcional: si está, k6 le manda sus métricas (testid=<modo>)
SALIDA_K6=()
PROM_NS="$(kubectl get svc -A --field-selector metadata.name=prometheus-service \
  -o jsonpath='{.items[0].metadata.namespace}' 2>/dev/null || true)"
if [ -n "$PROM_NS" ]; then
  echo "==> Prometheus encontrado en $PROM_NS: las métricas de k6 se verán en Grafana (testid=$MODO)"
  kubectl -n "$PROM_NS" port-forward svc/prometheus-service 9090:9090 >/dev/null 2>&1 &
  PIDS+=($!)
  sleep 2
  export K6_PROMETHEUS_RW_SERVER_URL="http://localhost:9090/api/v1/write"
  export K6_PROMETHEUS_RW_TREND_STATS="avg,p(95),p(99),max"
  SALIDA_K6=(-o experimental-prometheus-rw --tag "testid=$MODO")
else
  echo "==> Prometheus no encontrado: k6 solo imprimirá su resumen"
fi

echo "==> Guardando kubectl top pods cada 15 s en $SALIDA/top_pods.txt"
(
  while true; do
    { echo "--- $(date +%H:%M:%S)"; kubectl top pods -n "$NS" 2>&1; } >>"$SALIDA/top_pods.txt"
    sleep 15
  done
) &
PIDS+=($!)

echo "==> Corriendo k6 (modo $MODO)..."
set +e
k6 run \
  -e MODO="$MODO" \
  -e BASE_URL="http://localhost:$PUERTO_API" \
  -e USERS_URL="http://localhost:$PUERTO_USERS" \
  ${VUS:+-e VUS="$VUS"} \
  ${SEMILLA:+-e SEMILLA="$SEMILLA"} \
  ${K6_EMAIL:+-e K6_EMAIL="$K6_EMAIL"} \
  ${K6_PASSWORD:+-e K6_PASSWORD="$K6_PASSWORD"} \
  ${SALIDA_K6[@]+"${SALIDA_K6[@]}"} \
  --summary-export "$SALIDA/resumen.json" \
  "$DIR/carga.js" 2>&1 | tee "$SALIDA/k6.txt"
CODIGO=${PIPESTATUS[0]}
set -e

echo
echo "==> Resultados en $SALIDA"
case "$CODIGO" in
  0) echo "✅ Se cumplieron todos los SLOs (thresholds)." ;;
  99) echo "❌ Uno o más SLOs NO se cumplieron (revisa las líneas con ✗ en el resumen)." ;;
  *) echo "⚠️  k6 terminó con código $CODIGO (error de ejecución, revisa $SALIDA/k6.txt)." ;;
esac
exit "$CODIGO"

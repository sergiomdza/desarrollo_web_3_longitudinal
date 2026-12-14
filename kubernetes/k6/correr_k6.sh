#!/usr/bin/env bash
# =============================================================================
# Corre una prueba de K6 como Job dentro del cluster Kind y muestra su resultado.
#
# Uso:
#   bash kubernetes/k6/correr_k6.sh smoke
#   TARGET_VUS=30 bash kubernetes/k6/correr_k6.sh load
#   bash kubernetes/k6/correr_k6.sh resiliencia-auditoria
#
# Qué hace:
#   1. Publica scripts/*.js en el ConfigMap "k6-scripts".
#   2. Borra el Job anterior (un Job no se puede volver a ejecutar) y crea el nuevo.
#   3. Sigue los logs hasta que termine e indica si pasó o falló (thresholds).
#
# Requiere el stack levantado (kubernetes/levantar_todo.sh) y Prometheus con
# --web.enable-remote-write-receiver (ya está en monitoring_tools.yaml).
# =============================================================================
set -euo pipefail

NS="proyecto-final"
TEST="${1:-}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "$TEST" in
  smoke | load) ;;
  resiliencia-auditoria)
    exec "$DIR/correr_k6_resiliencia_auditoria.sh"
    ;;
  *)
    echo "Uso: bash $0 smoke|load|resiliencia-auditoria"
    exit 1
    ;;
esac

JOB="k6-$TEST"
TARGET_VUS="${TARGET_VUS:-30}"
TEST_ID="${TEST_ID:-load-${TARGET_VUS}-$(date -u +%Y%m%dT%H%M%SZ)}"
REPORT_DIR="$DIR/reportes/resultados/$(date -u +%Y%m%dT%H%M%SZ)-$TEST_ID"
MONITOR_PID=""

if [[ "$TEST" == "load" && ! "$TARGET_VUS" =~ ^[1-9][0-9]*$ ]]; then
  echo "TARGET_VUS debe ser un entero positivo."
  exit 1
fi

cleanup() {
  if [[ -n "$MONITOR_PID" ]] && kill -0 "$MONITOR_PID" 2>/dev/null; then
    kill "$MONITOR_PID"
    wait "$MONITOR_PID"
  fi
}
trap cleanup EXIT

echo "==> Verificando que el servicio a probar esté arriba..."
kubectl -n "$NS" get deployment notificaciones >/dev/null \
  || { echo "No existe deployment/notificaciones en $NS. Corre primero kubernetes/levantar_todo.sh"; exit 1; }
kubectl -n "$NS" rollout status deployment/notificaciones --timeout=60s
if [[ "$TEST" == "load" ]]; then
  kubectl -n "$NS" get deployment audits-api >/dev/null \
    || { echo "No existe deployment/audits-api en $NS."; exit 1; }
  kubectl -n "$NS" rollout status deployment/audits-api --timeout=60s
fi

echo "==> Publicando scripts en el ConfigMap k6-scripts..."
kubectl -n "$NS" create configmap k6-scripts --from-file="$DIR/scripts" \
  --dry-run=client -o yaml | kubectl apply -f -

if [[ "$TEST" == "load" ]]; then
  mkdir -p "$REPORT_DIR"
  kubectl -n "$NS" create configmap k6-settings \
    --from-literal="TARGET_VUS=$TARGET_VUS" \
    --from-literal="TEST_ID=$TEST_ID" \
    --dry-run=client -o yaml | kubectl apply -f -
  echo "==> Guardando especificaciones y métricas iniciales..."
  bash "$DIR/KindDiagnostico.bash" "$REPORT_DIR/diagnostico-inicial.log"
  echo "==> Muestreando CPU y memoria de los pods cada 5 segundos..."
  bash "$DIR/KindDiagnostico.bash" "$REPORT_DIR/recursos-durante-prueba.log" watch 5 \
    >/dev/null 2>&1 &
  MONITOR_PID=$!
fi

echo "==> Creando el Job $JOB..."
kubectl -n "$NS" delete job "$JOB" --ignore-not-found --wait=true
kubectl apply -f "$DIR/job_$TEST.yaml"

echo "==> Esperando a que arranque el pod..."
kubectl -n "$NS" wait --for=condition=Ready pod -l "job-name=$JOB" --timeout=120s \
  || echo "(el pod pudo terminar antes de reportar Ready; se muestran los logs igual)"

echo "==> Logs de K6 (Ctrl+C solo deja de mostrarlos; la prueba sigue corriendo):"
if [[ "$TEST" == "load" ]]; then
  kubectl -n "$NS" logs -f "job/$JOB" | tee "$REPORT_DIR/k6.log"
else
  kubectl -n "$NS" logs -f "job/$JOB"
fi

if [[ -n "$MONITOR_PID" ]]; then
  if ! kill -0 "$MONITOR_PID" 2>/dev/null; then
    echo "ERROR: dejó de funcionar la captura de métricas de pods." >&2
    exit 1
  fi
  cleanup
  MONITOR_PID=""
fi

echo "==> Resultado del Job:"
for _ in $(seq 1 30); do
  ok="$(kubectl -n "$NS" get job "$JOB" -o jsonpath='{.status.succeeded}')"
  ko="$(kubectl -n "$NS" get job "$JOB" -o jsonpath='{.status.failed}')"
  if [[ "$ok" == "1" || "$ko" == "1" ]]; then
    break
  fi
  sleep 1
done

if [[ "$TEST" == "load" ]]; then
  kubectl -n "$NS" logs -l app=notifications-backend --all-containers=true \
    --since=15m --prefix=true >"$REPORT_DIR/notificaciones.log"
  kubectl -n "$NS" logs -l app=audits-api --all-containers=true \
    --since=15m --prefix=true >"$REPORT_DIR/auditorias.log"
  cp "$DIR/reportes/plantilla_resultado.md" "$REPORT_DIR/reporte.md"
  printf 'VUs máximos: %s\nTest ID: %s\nJob: %s\n' \
    "$TARGET_VUS" "$TEST_ID" "$JOB" >"$REPORT_DIR/resultado.txt"
fi

if [[ "$ok" == "1" ]]; then
  echo "$JOB PASÓ: se cumplieron todos los thresholds."
  if [[ "$TEST" == "load" ]]; then
    printf 'Resultado: PASÓ\n' >>"$REPORT_DIR/resultado.txt"
    echo "Evidencia de la ejecución: $REPORT_DIR"
  else
    echo "El Job terminó correctamente."
  fi
else
  echo "$JOB FALLÓ: algún threshold no se cumplió (revisa los logs de K6)."
  if [[ "$TEST" == "load" ]]; then
    printf 'Resultado: FALLÓ\n' >>"$REPORT_DIR/resultado.txt"
    echo "Evidencia de la ejecución: $REPORT_DIR"
  fi
  exit 1
fi

cat <<EOF

Para ver las métricas en Grafana:
  kubectl -n $NS port-forward svc/grafana-service 3000:3000
  -> http://localhost:3000/d/k6-notificaciones   (testid = $TEST_ID)
EOF

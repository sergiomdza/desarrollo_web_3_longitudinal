#!/usr/bin/env bash
set -euo pipefail

NS="proyecto-final"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
REPORT_DIR="$DIR/reportes/resultados/${RUN_ID}-auditoria-resiliencia"
ORIGINAL_REPLICAS=""
AUDIT_SCALED_DOWN=0

mkdir -p "$REPORT_DIR"

for deployment in notificaciones audits-api; do
  kubectl -n "$NS" get deployment "$deployment" >/dev/null \
    || { echo "No existe deployment/$deployment en $NS."; exit 1; }
  kubectl -n "$NS" rollout status "deployment/$deployment" --timeout=120s
done

ORIGINAL_REPLICAS="$(kubectl -n "$NS" get deployment audits-api -o jsonpath='{.spec.replicas}')"
if [[ ! "$ORIGINAL_REPLICAS" =~ ^[1-9][0-9]*$ ]]; then
  echo "audits-api debe tener al menos una réplica antes de iniciar la prueba."
  exit 1
fi

restaurar_auditoria() {
  local exit_code=$?
  trap - EXIT INT TERM

  if [[ "$AUDIT_SCALED_DOWN" == "1" ]]; then
    echo "==> Restaurando audits-api a $ORIGINAL_REPLICAS réplicas..."
    if ! kubectl -n "$NS" scale deployment/audits-api --replicas="$ORIGINAL_REPLICAS"; then
      echo "ERROR: no se pudo restaurar el número original de réplicas de audits-api." >&2
      exit_code=1
    elif ! kubectl -n "$NS" rollout status deployment/audits-api --timeout=180s; then
      echo "ERROR: audits-api no terminó su recuperación." >&2
      exit_code=1
    else
      AUDIT_SCALED_DOWN=0
    fi
  fi

  exit "$exit_code"
}
trap restaurar_auditoria EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "==> Publicando scripts en el ConfigMap k6-scripts..."
kubectl -n "$NS" create configmap k6-scripts --from-file="$DIR/scripts" \
  --dry-run=client -o yaml | kubectl apply -f -

run_job() {
  local job_name="$1"
  local manifest="$2"
  local log_file="$3"
  local succeeded=""

  kubectl -n "$NS" delete job "$job_name" --ignore-not-found --wait=true
  kubectl apply -f "$DIR/$manifest"
  kubectl -n "$NS" wait --for=condition=Ready pod -l "job-name=$job_name" \
    --timeout=120s || echo "El pod pudo completar antes de alcanzar Ready."
  echo "==> Logs de $job_name..."
  kubectl -n "$NS" logs -f "job/$job_name" | tee "$log_file"

  for _ in $(seq 1 30); do
    succeeded="$(kubectl -n "$NS" get job "$job_name" -o jsonpath='{.status.succeeded}')"
    [[ "$succeeded" == "1" ]] && break
    sleep 1
  done

  if [[ "$succeeded" != "1" ]]; then
    echo "ERROR: $job_name no cumplió sus checks de K6." >&2
    return 1
  fi
}

echo "==> Apagando temporalmente el servicio de auditorías..."
AUDIT_SCALED_DOWN=1
kubectl -n "$NS" scale deployment/audits-api --replicas=0
kubectl -n "$NS" wait --for=delete pod -l app=audits-api --timeout=120s

run_job \
  k6-auditoria-caida \
  job_auditoria_caida.yaml \
  "$REPORT_DIR/k6-auditoria-caida.log"
kubectl -n "$NS" logs -l app=notifications-backend --all-containers=true \
  --since=10m --prefix=true >"$REPORT_DIR/notificaciones-durante-caida.log"

echo "==> Recuperando el servicio de auditorías..."
kubectl -n "$NS" scale deployment/audits-api --replicas="$ORIGINAL_REPLICAS"
kubectl -n "$NS" rollout status deployment/audits-api --timeout=180s
AUDIT_SCALED_DOWN=0

run_job \
  k6-auditoria-recuperacion \
  job_auditoria_recuperacion.yaml \
  "$REPORT_DIR/k6-auditoria-recuperacion.log"
kubectl -n "$NS" logs -l app=notifications-backend --all-containers=true \
  --since=10m --prefix=true >"$REPORT_DIR/notificaciones-despues-recuperacion.log"

cat >"$REPORT_DIR/resultado.txt" <<EOF
Prueba de resiliencia de auditorías
Fecha UTC: $RUN_ID
Réplicas originales de audits-api: $ORIGINAL_REPLICAS
Resultado de caída: 503 esperado y mutación no persistida (ver k6-auditoria-caida.log)
Resultado de recuperación: creación 201 y limpieza 204 (ver k6-auditoria-recuperacion.log)
Logs de notificaciones: notificaciones-durante-caida.log y notificaciones-despues-recuperacion.log
EOF

echo "Prueba de resiliencia completada. Evidencia: $REPORT_DIR"

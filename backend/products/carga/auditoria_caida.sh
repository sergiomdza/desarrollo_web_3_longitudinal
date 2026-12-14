#!/usr/bin/env bash
# =============================================================================
# [EXTRA] Prueba de carga con Auditoría caída: errores controlados y recuperación.
#
# Uso:
#   bash backend/products/carga/auditoria_caida.sh
#
# Línea de tiempo (6 min, 10 VUs constantes):
#   0:00  empieza k6 con Auditoría normal
#   2:00  kubectl scale deploy/audits-api --replicas=0   (Auditoría caída)
#   4:00  se regresa al número de réplicas que tenía       (recuperación)
#   6:00  termina k6
#
# Qué se espera ver:
#   - Lecturas: siguen respondiendo 200 y dentro del SLO (no usan Auditoría).
#   - Escrituras entre 2:00 y 4:00: 503 (o 504/502) con "dependencia": "auditoria"
#     y el cambio revertido; nunca un 500. Es el threshold errores_no_controlados.
#   - Después de 4:00: las escrituras vuelven a responder 2xx.
#   - En Grafana: la alerta de 5xx (si Espinosa ya la tiene) y el panel de
#     llamadas a Auditoría con resultado sin_conexion.
# Además de lo que guarda correr_carga.sh, deja eventos.txt con la hora exacta
# de cada cambio, para ubicarlo en Grafana y en el reporte.
# =============================================================================
set -euo pipefail

NS="${NS:-proyecto-final}"
AUDITORIA="${AUDITORIA:-audits-api}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SALIDA="$DIR/resultados/auditoria_caida-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$SALIDA"
export SALIDA

REPLICAS="$(kubectl -n "$NS" get deploy "$AUDITORIA" -o jsonpath='{.spec.replicas}')"
echo "==> $AUDITORIA tiene $REPLICAS réplicas; se restauran al final pase lo que pase"

evento() { echo "$(date +%H:%M:%S)  $*" | tee -a "$SALIDA/eventos.txt"; }

K6_PID=""
restaurar() {
  kubectl -n "$NS" scale deploy "$AUDITORIA" --replicas="$REPLICAS" >/dev/null 2>&1 || true
  [ -n "$K6_PID" ] && kill "$K6_PID" 2>/dev/null || true
}
trap restaurar EXIT

evento "inicio de k6 (Auditoría con $REPLICAS réplicas)"
bash "$DIR/correr_carga.sh" auditoria_caida &
K6_PID=$!

sleep 120
evento "Auditoría -> 0 réplicas"
kubectl -n "$NS" scale deploy "$AUDITORIA" --replicas=0

sleep 120
evento "Auditoría -> $REPLICAS réplicas"
kubectl -n "$NS" scale deploy "$AUDITORIA" --replicas="$REPLICAS"
kubectl -n "$NS" rollout status deploy "$AUDITORIA" --timeout=120s
evento "Auditoría lista otra vez"

set +e
wait "$K6_PID"
CODIGO=$?
K6_PID=""
set -e
evento "fin de k6 (código $CODIGO)"
exit "$CODIGO"

#!/usr/bin/env bash
# =============================================================================
# [EXTRA] Demostración: rollout de una imagen nueva sin errores para un cliente
# que hace requests continuas.
#
# Uso:
#   bash backend/products/k8s/demos/demo_rollout.sh <sha7>   # despliega esa imagen
#   bash backend/products/k8s/demos/demo_rollout.sh          # sin etiqueta: rollout restart
#                                                            # (mismos pasos, misma imagen)
#
# Qué la hace posible (backend_deployment.yaml):
#   - RollingUpdate con maxSurge 1 y maxUnavailable 0: primero arranca un pod
#     nuevo y solo cuando está Ready se quita uno viejo.
#   - readinessProbe: el pod nuevo no recibe tráfico hasta que /health responde.
#   - minReadySeconds 5: un pod que arranca y se cae no cuenta como disponible.
#   - preStop "sleep 5": el pod viejo sigue atendiendo mientras el Service deja
#     de mandarle tráfico; después Uvicorn termina las requests en curso.
#
# Resultado esperado: 0 respuestas distintas de 200.
# Nota: con <sha7> el cambio queda solo en el cluster; para que sea permanente,
# usa actualizar_imagen.sh y haz commit del manifiesto.
# =============================================================================
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_cliente.sh
source "$DIR/_cliente.sh"

TAG="${1:-}"
DEPLOY="deploy/categorias-ubicaciones-api"
CLIENTE="cliente-rollout"

momento() { echo "[$(date +%H:%M:%S)] $*"; }

momento "Imagen actual: $(kubectl -n "$NS" get "$DEPLOY" -o jsonpath='{.spec.template.spec.containers[0].image}')"
momento "Iniciando el cliente (90 s)..."
iniciar_cliente "$CLIENTE" 90

sleep 10
if [ -n "$TAG" ]; then
  momento "Rollout a ghcr.io/sergiomdza/categorias-ubicaciones:$TAG"
  kubectl -n "$NS" set image "$DEPLOY" "categorias-ubicaciones=ghcr.io/sergiomdza/categorias-ubicaciones:$TAG"
else
  momento "Rollout restart (pods nuevos con la misma imagen)"
  kubectl -n "$NS" rollout restart "$DEPLOY"
fi
kubectl -n "$NS" rollout status "$DEPLOY" --timeout=300s
momento "Rollout terminado. Pods:"
kubectl -n "$NS" get pods -l app=categorias-ubicaciones -o wide
kubectl -n "$NS" rollout history "$DEPLOY" | tail -4

momento "Esperando a que termine el cliente..."
esperar_cliente "$CLIENTE"
momento "Resultado del cliente:"
set +e
resumen_cliente "$CLIENTE"
SIN_ERRORES=$?
set -e
kubectl -n "$NS" delete pod "$CLIENTE" --wait=false >/dev/null

echo
if [ "$SIN_ERRORES" = 0 ]; then
  echo "✅ Rollout sin errores: el cliente recibió 200 en todas sus requests."
else
  echo "❌ Hubo respuestas distintas de 200 durante el rollout (revisa arriba)."
  exit 1
fi

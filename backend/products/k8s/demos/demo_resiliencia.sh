#!/usr/bin/env bash
# =============================================================================
# Demostración: al borrar un pod del API el servicio sigue respondiendo y los
# datos se conservan.
#
# Uso:
#   bash backend/products/k8s/demos/demo_resiliencia.sh           # borra un pod del API
#   bash backend/products/k8s/demos/demo_resiliencia.sh --mongo   # además borra mongo-0
#
# Qué pasa:
#   0 s   un cliente dentro del cluster crea un activo y empieza a pedirlo
#         (GET /activos/{id}) cada 0.2 s por el Service
#   10 s  se borra uno de los pods del API
#         -> la otra réplica sigue atendiendo: todas las respuestas son 200;
#            el Deployment crea un pod nuevo para volver a 2
#   30 s  (con --mongo) se borra mongo-0
#         -> mientras Mongo reinicia, el API responde 503 controlado (hay una
#            sola réplica de Mongo); en cuanto vuelve, el MISMO activo regresa
#            con 200: los datos viven en el volumen persistente (PVC), no en el pod
#
# Para la evidencia, captura la salida de este script y, en otra terminal:
#   kubectl -n proyecto-final get pods -l app=categorias-ubicaciones -w
# =============================================================================
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=_cliente.sh
source "$DIR/_cliente.sh"

CON_MONGO=0
[ "${1:-}" = "--mongo" ] && CON_MONGO=1
DURACION=$((CON_MONGO ? 120 : 60))
CLIENTE="cliente-resiliencia"

momento() { echo "[$(date +%H:%M:%S)] $*"; }

momento "Pods del API antes:"
kubectl -n "$NS" get pods -l app=categorias-ubicaciones -o wide

momento "Iniciando el cliente ($DURACION s)..."
iniciar_cliente "$CLIENTE" "$DURACION"

sleep 10
VICTIMA="$(kubectl -n "$NS" get pods -l app=categorias-ubicaciones -o jsonpath='{.items[0].metadata.name}')"
momento "Borrando el pod $VICTIMA"
kubectl -n "$NS" delete pod "$VICTIMA" --wait=false

if [ "$CON_MONGO" = 1 ]; then
  sleep 20
  momento "Borrando mongo-0 (el volumen persistente se queda)"
  kubectl -n "$NS" delete pod mongo-0 --wait=false
  kubectl -n "$NS" get pvc
fi

momento "Esperando a que termine el cliente..."
esperar_cliente "$CLIENTE"

momento "Pods del API después (uno es nuevo):"
kubectl -n "$NS" get pods -l app=categorias-ubicaciones -o wide

momento "Resultado del cliente:"
set +e
resumen_cliente "$CLIENTE"
SIN_ERRORES=$?
set -e
kubectl -n "$NS" delete pod "$CLIENTE" --wait=false >/dev/null

echo
if [ "$CON_MONGO" = 1 ]; then
  echo "Con --mongo se esperan algunos 503 mientras mongo-0 reinicia; lo importante es que"
  echo "las últimas respuestas son 200 para el mismo activo: los datos sobrevivieron al pod."
elif [ "$SIN_ERRORES" = 0 ]; then
  echo "✅ El servicio respondió 200 todo el tiempo aunque se borró un pod, y el activo seguía ahí."
else
  echo "❌ Hubo respuestas distintas de 200 al borrar el pod (revisa arriba)."
  exit 1
fi

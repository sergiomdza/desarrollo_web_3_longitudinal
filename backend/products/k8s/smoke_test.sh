#!/usr/bin/env bash
# =============================================================================
# Prueba de humo: despliega Mongo + el API con una imagen dada en el cluster
# actual y verifica que /health responda con la base de datos conectada.
#
# La usa el pipeline (en un cluster kind efímero, con la imagen recién
# construida) antes de publicarla. También se puede correr a mano:
#   bash backend/products/k8s/smoke_test.sh categorias-ubicaciones:ci
#
# Si algo falla, imprime pods, eventos y logs, y termina con código 1.
# =============================================================================
set -euo pipefail

IMAGEN="${1:?Uso: $0 <imagen>}"
NS="proyecto-final"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ="$(cd "$DIR/../../.." && pwd)"
PUERTO="${PUERTO:-18000}"
PF_PID=""

diagnostico() {
  echo "::group::Diagnóstico"
  kubectl -n "$NS" get pods -o wide || true
  kubectl -n "$NS" get events --sort-by=.lastTimestamp | tail -30 || true
  kubectl -n "$NS" describe deploy/categorias-ubicaciones-api | tail -40 || true
  kubectl -n "$NS" logs deploy/categorias-ubicaciones-api --tail=50 || true
  echo "::endgroup::"
}
terminar() {
  local codigo=$?
  [ -n "$PF_PID" ] && kill "$PF_PID" 2>/dev/null || true
  [ "$codigo" -ne 0 ] && diagnostico
  exit "$codigo"
}
trap terminar EXIT

echo "==> Namespace, Mongo y configuración"
kubectl apply -f "$DIR/namespace.yaml"
kubectl apply -f "$RAIZ/kubernetes/mongo_statefulset.yaml"
kubectl apply -f "$DIR/secret.yaml" -f "$DIR/backend_configmap.yaml"

echo "==> API con la imagen $IMAGEN"
# Se cambia solo la línea de la imagen; el resto es el manifiesto real
# (probes, recursos, securityContext), así la prueba también lo valida.
sed "s#image: ghcr.io/sergiomdza/categorias-ubicaciones:.*#image: ${IMAGEN}#" \
  "$DIR/backend_deployment.yaml" | kubectl apply -f -
kubectl apply -f "$DIR/pdb.yaml"

echo "==> Esperando a Mongo y al API"
kubectl -n "$NS" rollout status statefulset/mongo --timeout=240s
kubectl -n "$NS" rollout status deploy/categorias-ubicaciones-api --timeout=240s

echo "==> GET /health"
kubectl -n "$NS" port-forward svc/categorias-ubicaciones-service "$PUERTO:8000" >/dev/null 2>&1 &
PF_PID=$!
RESPUESTA=""
for _ in $(seq 1 30); do
  RESPUESTA="$(curl -fsS "http://localhost:$PUERTO/health" 2>/dev/null)" && break
  sleep 2
done
echo "$RESPUESTA"

# Tiene que estar vivo Y conectado a Mongo: si el Secret o el ConfigMap
# estuvieran mal, /health diría "database": "unreachable".
echo "$RESPUESTA" | grep -q '"status":"ok"' || { echo "❌ /health no respondió ok"; exit 1; }
echo "$RESPUESTA" | grep -q '"database":"ok"' || { echo "❌ el API no se conecta a Mongo"; exit 1; }
echo "✅ Prueba de humo superada: el API responde y está conectado a Mongo"

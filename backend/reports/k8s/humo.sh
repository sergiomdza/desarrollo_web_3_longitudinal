#!/usr/bin/env bash
# Prueba de humo: crea un cluster Kind efímero, despliega MongoDB y Reportes con la imagen
# indicada, espera a que esté listo y verifica /health y una lectura. Siempre borra el cluster.
#   ./k8s/humo.sh <imagen>
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

IMAGEN="${1:?Uso: humo.sh <imagen>}"
CLUSTER="humo-reportes"
k() { kubectl --context "kind-$CLUSTER" "$@"; }

ANTERIOR="$(kubectl config current-context 2>/dev/null || true)"

diagnostico() {
  CODIGO=$?
  if [ $CODIGO -ne 0 ]; then
    echo "La prueba de humo FALLÓ" >&2
    k -n proyecto-final get pods -o wide || true
    k -n proyecto-final describe pod -l app=reportes-backend | tail -20 || true
    k -n proyecto-final logs -l app=reportes-backend --tail=30 || true
  fi
  kind delete cluster --name "$CLUSTER"
  # Kind cambia el contexto de kubectl al crear y al borrar: se deja como estaba.
  [ -z "$ANTERIOR" ] || kubectl config use-context "$ANTERIOR"
  exit $CODIGO
}
trap diagnostico EXIT

kind create cluster --name "$CLUSTER" --wait 120s
kind load docker-image "$IMAGEN" --name "$CLUSTER"
k create namespace proyecto-final
k apply -f ../../../kubernetes/mongo_statefulset.yaml -f configmap.yaml -f secret.yaml -f service.yaml
k -n proyecto-final rollout status statefulset/mongo --timeout=180s
sed "s#image: ghcr.io/.*-reports:.*#image: $IMAGEN#" deployment.yaml | k apply -f -
k -n proyecto-final rollout status deployment/reportes-backend --timeout=120s

# Desde dentro del cluster, a través del Service. /reportes además comprueba MongoDB.
k -n proyecto-final exec deploy/reportes-backend -- python -c '
import httpx
for ruta in ("/health", "/reportes"):
    r = httpx.get(f"http://reportes-service:8000{ruta}", timeout=5)
    print(ruta, r.status_code, r.text)
    r.raise_for_status()
'
echo "Prueba de humo correcta"

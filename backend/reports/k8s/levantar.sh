#!/usr/bin/env bash
# Levanta Reportes & Analítica desde cero en Kind: cluster, MongoDB, dependencias,
# servicio, HPA, observabilidad y datos de prueba. Se puede correr varias veces.
#
#   ./k8s/levantar.sh           usa la imagen publicada por el pipeline (la de los manifiestos)
#   ./k8s/levantar.sh --local   construye la imagen del código actual y la carga en Kind
#
# Variables opcionales: CLUSTER (web3), TIMEOUT (300s)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CLUSTER="${CLUSTER:-web3}"
TIMEOUT="${TIMEOUT:-300s}"
COMUNES="../../../kubernetes"
IMAGEN="ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-reports"
METRICS_SERVER="https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.1/components.yaml"

k() { kubectl --context "kind-$CLUSTER" "$@"; }
paso() { printf '\n==> %s\n' "$*"; }
esperar() { k -n proyecto-final rollout status "$1" --timeout="$TIMEOUT"; }

paso "Cluster $CLUSTER"
if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --config kind-config.yaml
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null
k create namespace proyecto-final --dry-run=client -o yaml | k apply -f -

if [ "${1:-}" = "--local" ]; then
  # El tag sale del contenido de la imagen: si el código cambia, el Deployment se actualiza.
  paso "Construyendo la imagen local"
  docker build -q -t reportes-local ..
  TAG="local-$(docker image inspect reportes-local --format '{{.Id}}' | cut -d: -f2 | cut -c1-12)"
  docker tag reportes-local "$IMAGEN:$TAG"
  kind load docker-image "$IMAGEN:$TAG" --name "$CLUSTER"
else
  TAG="$(sed -n "s#.*image: $IMAGEN:##p" deployment.yaml)"
  if [ "$TAG" = "SHA_DEL_COMMIT" ]; then
    echo "deployment.yaml todavía no tiene una imagen fija: corre ./k8s/fijar_imagen.sh o usa --local" >&2
    exit 1
  fi
fi
# Aplica un manifiesto nuestro con el tag elegido.
aplicar() { sed "s#\(image: $IMAGEN:\).*#\1$TAG#" "$1" | k apply -f -; }

paso "MongoDB"
k apply -f "$COMUNES/mongo_statefulset.yaml"
esperar statefulset/mongo

paso "metrics-server (lo necesitan el HPA y kubectl top)"
k apply -f "$METRICS_SERVER" >/dev/null
if ! k -n kube-system get deploy metrics-server -o yaml | grep -q -- --kubelet-insecure-tls; then
  k -n kube-system patch deploy metrics-server --type=json \
    -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
fi

paso "Dependencias: Usuarios, Auditoría, Categorías y Préstamos"
k apply -f dependencias/
for d in backend audits-api categorias-ubicaciones-api requests-backend; do esperar "deployment/$d"; done

paso "Reportes & Analítica ($TAG)"
k apply -f configmap.yaml -f secret.yaml -f service.yaml
aplicar deployment.yaml
k apply -f hpa.yaml
esperar deployment/reportes-backend

paso "Datos de prueba"
k -n proyecto-final delete job reportes-semilla --ignore-not-found
aplicar semilla.yaml
k -n proyecto-final wait --for=condition=complete job/reportes-semilla --timeout="$TIMEOUT"
k -n proyecto-final logs job/reportes-semilla

paso "Observabilidad: Prometheus, Grafana, Loki y Alloy"
k apply -f "$COMUNES/monitoring_tools.yaml" -f "$COMUNES/logging.yaml"
for d in prometheus grafana loki alloy; do esperar "deployment/$d"; done
CLUSTER="$CLUSTER" ./observabilidad/importar.sh

paso "Listo"
k -n proyecto-final get pods,hpa
cat <<FIN

  kubectl -n proyecto-final port-forward svc/reportes-service 8000:8000   -> http://localhost:8000/docs
  kubectl -n proyecto-final port-forward svc/grafana-service 3000:3000    -> http://localhost:3000  (grafana_admin / web3)
FIN

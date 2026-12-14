#!/usr/bin/env bash
# =============================================================================
# Levanta DESDE CERO, en kind, el módulo Categorías & Ubicaciones con todo lo
# que necesita para funcionar y observarse:
#
#   cluster kind "web3" (1 control-plane + 2 workers) + metrics-server
#   MongoDB (StatefulSet con volumen persistente)
#   Usuarios (equipo 5) y Auditoría (equipo 1), con las imágenes que esos
#     equipos publican en GHCR y sus propios manifiestos
#   Prometheus + Grafana + Loki + Alloy (stack compartido del namespace)
#   nuestro API (Deployment + Service + HPA + PDB + Service de métricas)
#   el dashboard de Grafana y la alerta del SLO
#
# Uso (Mac, Linux o Git Bash en Windows, desde cualquier carpeta):
#   bash backend/products/k8s/setup_app.sh
#   IMAGE_TAG=a1b2c3d bash backend/products/k8s/setup_app.sh   # otra imagen
#   CLUSTER=otro bash backend/products/k8s/setup_app.sh
#
# Es idempotente: si el cluster ya existe lo reutiliza y aplica los cambios.
# Requisitos: Docker Desktop abierto, kind, kubectl, curl y Python 3.
# =============================================================================
set -euo pipefail

CLUSTER="${CLUSTER:-web3}"
NS="proyecto-final"
TIMEOUT="${TIMEOUT:-300s}"
METRICS_SERVER_VERSION="v0.9.1"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ="$(cd "$DIR/../../.." && pwd)"
K8S="$RAIZ/kubernetes"
IMAGEN_BASE="ghcr.io/sergiomdza/categorias-ubicaciones"
FALLOS=()
PF_PID=""

paso() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
aviso() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
limpiar() { [ -n "$PF_PID" ] && kill "$PF_PID" 2>/dev/null || true; }
trap limpiar EXIT

esperar() { # esperar <namespace> <tipo/nombre>
  kubectl -n "$1" rollout status "$2" --timeout="$TIMEOUT" || FALLOS+=("$2")
}

# --- 0. Herramientas e imagen ------------------------------------------------
paso "Verificando herramientas"
for cmd in docker kind kubectl curl; do
  command -v "$cmd" >/dev/null || { echo "Falta '$cmd' en el PATH"; exit 1; }
done
PY=""
for cmd in python3 python py; do
  if "$cmd" -c 'import sys' >/dev/null 2>&1; then PY="$cmd"; break; fi
done
[ -n "$PY" ] || { echo "Falta Python 3 (python3, python o py)"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker no está corriendo: abre Docker Desktop y reintenta."; exit 1; }

TAG_MANIFIESTO="$(sed -n "s#.*image: ${IMAGEN_BASE}:\(.*\)#\1#p" "$DIR/backend_deployment.yaml")"
TAG="${IMAGE_TAG:-$TAG_MANIFIESTO}"
if [ "$TAG" = "pendiente-sha" ] || [ -z "$TAG" ]; then
  echo "El Deployment todavía no apunta a una imagen publicada."
  echo "Haz push para que el pipeline publique la imagen y luego corre:"
  echo "  bash backend/products/k8s/actualizar_imagen.sh"
  echo "(o pasa una etiqueta existente: IMAGE_TAG=<sha7> bash $0)"
  exit 1
fi
echo "Imagen del API: ${IMAGEN_BASE}:${TAG}"

# --- 1. Cluster y metrics-server ----------------------------------------------
paso "Cluster kind '$CLUSTER'"
if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --config "$DIR/kind-config.yaml"
else
  echo "Ya existe, se reutiliza."
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

paso "metrics-server ${METRICS_SERVER_VERSION} (kubectl top y el HPA)"
kubectl apply -f "https://github.com/kubernetes-sigs/metrics-server/releases/download/${METRICS_SERVER_VERSION}/components.yaml"
# Los kubelets de kind usan certificados autofirmados: sin este flag,
# metrics-server no puede leerlos.
if ! kubectl -n kube-system get deploy metrics-server -o jsonpath='{.spec.template.spec.containers[0].args}' \
  | grep -q -- '--kubelet-insecure-tls'; then
  kubectl -n kube-system patch deploy metrics-server --type=json \
    -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
fi

# --- 2. Namespace y MongoDB ----------------------------------------------------
paso "Namespace $NS y MongoDB"
kubectl apply -f "$DIR/namespace.yaml"
kubectl apply -f "$K8S/mongo_statefulset.yaml"
esperar "$NS" statefulset/mongo

# --- 3. Dependencias: Usuarios y Auditoría -------------------------------------
paso "Usuarios (equipo 5) y Auditoría (equipo 1)"
kubectl apply -f "$K8S/users/backend_deployment.yaml"
kubectl apply -f "$K8S/audits/backend_deployment.yaml" -f "$K8S/audits/metrics_service.yaml"

# --- 4. Observabilidad ---------------------------------------------------------
paso "Prometheus + Grafana + Loki + Alloy"
kubectl apply -f "$K8S/monitoring_tools.yaml"
kubectl apply -f "$K8S/logging.yaml"
# Prometheus y Alloy no recargan sus ConfigMaps solos
kubectl -n "$NS" rollout restart deploy prometheus alloy

# --- 5. Nuestro módulo ---------------------------------------------------------
paso "Categorías & Ubicaciones"
kubectl apply -f "$DIR/secret.yaml" -f "$DIR/backend_configmap.yaml"
sed "s#image: ${IMAGEN_BASE}:.*#image: ${IMAGEN_BASE}:${TAG}#" "$DIR/backend_deployment.yaml" | kubectl apply -f -
kubectl apply -f "$DIR/hpa.yaml" -f "$DIR/pdb.yaml" -f "$DIR/observabilidad/metrics_service.yaml"

paso "Esperando a que todo esté listo"
esperar kube-system deploy/metrics-server
for d in backend audits-api categorias-ubicaciones-api prometheus grafana loki alloy; do
  esperar "$NS" "deploy/$d"
done

# --- 6. Dashboard y alerta en Grafana ------------------------------------------
paso "Dashboard y alerta del SLO en Grafana"
GRAFANA_USER="$(kubectl -n "$NS" get secret grafana-secret -o jsonpath='{.data.GRAFANA_USERNAME}' | base64 --decode)"
GRAFANA_PASS="$(kubectl -n "$NS" get secret grafana-secret -o jsonpath='{.data.GRAFANA_PASSWORD}' | base64 --decode)"
kubectl -n "$NS" port-forward svc/grafana-service 13001:3000 >/dev/null 2>&1 &
PF_PID=$!
listo=0
for _ in $(seq 1 40); do
  curl -sf http://localhost:13001/api/health >/dev/null && { listo=1; break; }
  sleep 1
done
if [ "$listo" = 1 ]; then
  codigo="$("$PY" -c 'import json,sys; print(json.dumps({"dashboard": json.load(open(sys.argv[1], encoding="utf-8")), "overwrite": True}))' \
    "$DIR/observabilidad/grafana_dashboard.json" \
    | curl -s -o /dev/null -w '%{http_code}' -u "$GRAFANA_USER:$GRAFANA_PASS" \
      -H 'Content-Type: application/json' -X POST http://localhost:13001/api/dashboards/db --data-binary @-)"
  if [ "$codigo" = 200 ]; then echo "Dashboard importado"; else aviso "Dashboard: HTTP $codigo"; FALLOS+=(dashboard); fi
  GRAFANA_URL=http://localhost:13001 GRAFANA_USER="$GRAFANA_USER" GRAFANA_PASSWORD="$GRAFANA_PASS" \
    bash "$DIR/observabilidad/crear_alerta_slo.sh" || { aviso "No se pudo crear la alerta"; FALLOS+=(alerta); }
else
  aviso "Grafana no respondió; importa el dashboard a mano (README)."
  FALLOS+=(grafana)
fi

# --- 7. Resumen ----------------------------------------------------------------
paso "Estado final"
kubectl -n "$NS" get pods -o wide
kubectl -n "$NS" get hpa categorias-ubicaciones-api || true
if [ "${#FALLOS[@]}" -gt 0 ]; then
  aviso "Con problemas: ${FALLOS[*]}"
  aviso "Revisa: kubectl -n $NS describe pod <pod>  /  kubectl -n $NS logs deploy/<deployment>"
fi

cat <<EOF

Accesos (cada uno en otra terminal):
  kubectl -n $NS port-forward svc/categorias-ubicaciones-service 8000:8000   # http://localhost:8000/docs
  kubectl -n $NS port-forward svc/users-service 8001:8000                    # login: POST /auth/token
  kubectl -n $NS port-forward svc/grafana-service 3000:3000                  # http://localhost:3000 ($GRAFANA_USER)
  kubectl -n $NS port-forward svc/prometheus-service 9090:9090               # http://localhost:9090/targets

Demostraciones:
  bash backend/products/k8s/demos/demo_resiliencia.sh   # borrar un pod sin cortar el servicio
  bash backend/products/k8s/demos/demo_rollout.sh       # rollout sin errores
EOF

[ "${#FALLOS[@]}" -eq 0 ]

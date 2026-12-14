#!/usr/bin/env bash
# =============================================================================
# Equipo 6 - Notificaciones: levanta el módulo CON SUS DEPENDENCIAS en Kind
# (equivalente de levantar_notificaciones.ps1 para macOS / Linux).
#
#   MongoDB + Usuarios (Equipo 5) + Notificaciones + metrics-server (HPA)
#   + Prometheus/Grafana/Loki/Alloy + dashboard y alerta de Grafana.
#
# Uso (desde la raíz del repo):
#   bash backend/notifications/k8s/levantar_notificaciones.sh            # jala la imagen de GHCR
#   CONSTRUIR=1 bash backend/notifications/k8s/levantar_notificaciones.sh  # construye con el código local
#   (En Mac con Apple Silicon conviene CONSTRUIR=1: la imagen publicada es amd64.)
# =============================================================================
set -uo pipefail

CLUSTER="${CLUSTER:-web3}"
NS=proyecto-final
TIMEOUT="${TIMEOUT:-300s}"
CONSTRUIR="${CONSTRUIR:-0}"
K8S_DIR="$(cd "$(dirname "$0")" && pwd)"
MODULO="$(cd "$K8S_DIR/.." && pwd)"
REPO="$(cd "$K8S_DIR/../../.." && pwd)"
COMP="$REPO/kubernetes"
GUSER=grafana_admin
GPASS=web3
FALLOS=()

exec > >(tee "$K8S_DIR/ultima_ejecucion.log") 2>&1

paso() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
aviso() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
esperar() { kubectl -n "${2:-$NS}" rollout status "$1" --timeout="$TIMEOUT" || { FALLOS+=("$1"); aviso "$1 no quedó listo"; }; }

# Jala la imagen; si no se puede, la construye. Devuelve 0 si se jaló.
asegurar_imagen() { # imagen contexto dockerfile forzar
  if [ "$4" != "1" ] && docker pull "$1" >/dev/null 2>&1; then echo "  Imagen jalada: $1"; return 0; fi
  [ "$4" != "1" ] && aviso "No se pudo jalar $1; se construye con el código local."
  docker build -t "$1" -f "$3" "$2" || FALLOS+=("build $1")
  return 1
}

paso 'Verificando herramientas'
for c in docker kind kubectl git curl; do command -v "$c" >/dev/null || { echo "Falta $c"; exit 1; }; done
docker info >/dev/null 2>&1 || { echo 'Docker no está corriendo.'; exit 1; }

paso "Cluster Kind '$CLUSTER'"
if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --config "$COMP/products/kind-config.yaml" || exit 1
else echo 'Ya existe, se reutiliza.'; fi
kubectl config use-context "kind-$CLUSTER" >/dev/null
kubectl get namespace "$NS" >/dev/null 2>&1 || kubectl create namespace "$NS"

paso 'metrics-server (con --kubelet-insecure-tls para Kind)'
kubectl -n kube-system get deployment metrics-server >/dev/null 2>&1 || \
  kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
if ! kubectl -n kube-system get deployment metrics-server -o jsonpath='{.spec.template.spec.containers[0].args}' | grep -q kubelet-insecure-tls; then
  kubectl -n kube-system patch deployment metrics-server --type=json \
    -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
fi
esperar deployment/metrics-server kube-system

paso 'MongoDB + Prometheus + Grafana + Loki + Alloy'
kubectl apply -f "$COMP/mongo_statefulset.yaml"
kubectl apply -f "$COMP/monitoring_tools.yaml"
kubectl apply -f "$COMP/logging.yaml"
kubectl -n "$NS" rollout restart deployment prometheus alloy >/dev/null
esperar statefulset/mongo
for d in prometheus grafana loki alloy; do esperar "deployment/$d"; done

paso 'Dependencia: Usuarios (manifiesto de kubernetes/users del Equipo 5)'
USERS_YAML="$COMP/users/backend_deployment.yaml"
USERS_IMG="$(grep -m1 -oE 'image:\s*\S+' "$USERS_YAML" | awk '{print $2}')"
if asegurar_imagen "$USERS_IMG" "$REPO/backend/users" "$REPO/backend/users/dockerfile" 0; then JALADA=1; else JALADA=0; fi
kind load docker-image "$USERS_IMG" --name "$CLUSTER"
kubectl apply -f "$USERS_YAML"
[ "$JALADA" = 0 ] && kubectl -n "$NS" patch deployment backend --type=json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/imagePullPolicy","value":"IfNotPresent"}]'
esperar deployment/backend

paso 'Notificaciones (Equipo 6)'
IMG="$(grep -m1 -oE 'image:\s*\S+' "$K8S_DIR/deployment.yaml" | awk '{print $2}')"
if [[ "$IMG" == *SHA_PENDIENTE ]]; then IMG="${IMG%SHA_PENDIENTE}$(git -C "$REPO" rev-parse HEAD)"; CONSTRUIR=1; fi
echo "  Imagen: $IMG"
asegurar_imagen "$IMG" "$MODULO" "$MODULO/Dockerfile" "$CONSTRUIR"
kind load docker-image "$IMG" --name "$CLUSTER"
for f in configmap secret service deployment hpa pdb; do kubectl apply -f "$K8S_DIR/$f.yaml"; done
kubectl -n "$NS" set image deployment/notificaciones "notificaciones=$IMG" >/dev/null
esperar deployment/notificaciones

paso 'Grafana: dashboard y alerta'
kubectl -n "$NS" port-forward svc/grafana-service 13000:3000 >/dev/null 2>&1 & PF=$!
G=http://localhost:13000
for _ in $(seq 1 60); do curl -fs "$G/api/health" >/dev/null && break; sleep 2; done
printf '{"dashboard":%s,"overwrite":true}' "$(cat "$K8S_DIR/grafana/notificaciones-dashboard.json")" | \
  curl -fsS -u "$GUSER:$GPASS" -H 'Content-Type: application/json' -X POST "$G/api/dashboards/db" --data-binary @- && echo
curl -s -u "$GUSER:$GPASS" -H 'Content-Type: application/json' -X POST "$G/api/folders" -d '{"uid":"equipo6-alertas","title":"Notificaciones - alertas"}' >/dev/null
PROM_UID="$(curl -fsS -u "$GUSER:$GPASS" "$G/api/datasources/name/Prometheus" | sed -E 's/.*"uid":"([^"]+)".*/\1/')"
REGLA="$(sed "s/__PROM_UID__/$PROM_UID/" "$K8S_DIR/grafana/alerta-slo-5xx.json")"
curl -fsS -u "$GUSER:$GPASS" -H 'Content-Type: application/json' -H 'X-Disable-Provenance: true' \
  -X PUT "$G/api/v1/provisioning/alert-rules/notificaciones-slo-5xx" --data-binary "$REGLA" >/dev/null 2>&1 || \
curl -fsS -u "$GUSER:$GPASS" -H 'Content-Type: application/json' -H 'X-Disable-Provenance: true' \
  -X POST "$G/api/v1/provisioning/alert-rules" --data-binary "$REGLA" >/dev/null || FALLOS+=(alerta)
echo '  Alerta "Notificaciones - SLO errores 5xx > 1 %" creada.'
kill "$PF" 2>/dev/null

paso 'Estado'
kubectl -n "$NS" get pods -o wide
kubectl -n "$NS" get hpa
cat <<EOF

Abre los túneles en otra terminal (o con OpenLens):
  kubectl -n $NS port-forward svc/notificaciones 8005:80          -> http://localhost:8005/docs
  kubectl -n $NS port-forward svc/users-service 8001:8000          -> http://localhost:8001/docs
  kubectl -n $NS port-forward svc/prometheus-service 9090:9090     -> http://localhost:9090/targets
  kubectl -n $NS port-forward svc/grafana-service 3000:3000        -> http://localhost:3000/d/notificaciones ($GUSER / $GPASS)
EOF
if [ ${#FALLOS[@]} -gt 0 ]; then aviso "Terminó con problemas en: ${FALLOS[*]}"; exit 1; fi
printf '\n\033[1;32mTodo listo.\033[0m\n'

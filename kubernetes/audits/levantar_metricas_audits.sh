#!/usr/bin/env bash
# =============================================================================
# Levanta las métricas del módulo de Auditorías en el cluster local de Kind
# y carga el dashboard de Grafana.
#
# Uso (desde la raíz del repositorio):
#   bash kubernetes/audits/levantar_metricas_audits.sh
#
# Qué hace:
#   1. Construye la imagen de audits con el código local y la carga en Kind
#      (el CI solo publica imagen al hacer push a equipo_1).
#   2. Actualiza el Deployment audits-api para usar esa imagen.
#   3. Aplica monitoring_tools.yaml (Prometheus + Grafana) en proyecto-final
#      y reinicia ambos para que tomen la configuración nueva.
#   4. Importa dashboard y alertas con importar_dashboard_audits.sh.
#   NOTA: la imagen audits-api:local es solo para desarrollo; el despliegue entregable
#   usa la imagen por SHA (backend/audits/ci/render.sh).
# =============================================================================
set -euo pipefail

NS="proyecto-final"
IMAGE="audits-api:local"
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

paso() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

# --- 0. Verificaciones -------------------------------------------------------
paso "Verificando herramientas y cluster"
for cmd in docker kind kubectl curl; do
  command -v "$cmd" >/dev/null || { echo "Falta '$cmd' en el PATH"; exit 1; }
done
docker info >/dev/null 2>&1 || { echo "Docker no está corriendo. Abre Docker Desktop y vuelve a intentar."; exit 1; }
CLUSTER="$(kind get clusters | head -n1)"
[ -n "$CLUSTER" ] || { echo "No hay cluster de Kind. Créalo con: kind create cluster"; exit 1; }
echo "Cluster Kind: $CLUSTER"
kubectl get namespace "$NS" >/dev/null || { echo "No existe el namespace $NS (ver backend/audits/README.md)"; exit 1; }
kubectl -n "$NS" get deployment audits-api >/dev/null || {
  echo "No existe audits-api; aplicando kubernetes/audits/backend_deployment.yaml"
  kubectl apply -f "$REPO_ROOT/kubernetes/audits/backend_deployment.yaml"
}

# Evitar duplicar el stack compartido si ya existe en otro namespace.
for componente in prometheus grafana; do
  otros="$(kubectl get deployment -A -l "app=$componente" -o jsonpath='{range .items[*]}{.metadata.namespace}{"\n"}{end}' | sort -u | grep -vx "$NS" || true)"
  if [ -n "$otros" ]; then
    echo "$componente ya existe en: $otros. Reutiliza esa instancia; no se creará otra."
    echo "Para importar en esa instancia: MONITORING_NS=<namespace> bash kubernetes/audits/importar_dashboard_audits.sh"
    exit 1
  fi
done

# --- 1. Imagen local ---------------------------------------------------------
paso "Construyendo imagen $IMAGE"
docker build -t "$IMAGE" "$REPO_ROOT/backend/audits"
paso "Cargando imagen en Kind"
kind load docker-image "$IMAGE" --name "$CLUSTER"

# --- 2. Deployment de audits -------------------------------------------------
paso "Actualizando Deployment audits-api"
kubectl -n "$NS" patch deployment audits-api --type=json -p='[
  {"op":"replace","path":"/spec/template/spec/containers/0/image","value":"'"$IMAGE"'"},
  {"op":"replace","path":"/spec/template/spec/containers/0/imagePullPolicy","value":"IfNotPresent"}
]'
# Conservar las réplicas: Prometheus descubre cada pod mediante audits-metrics.
kubectl apply -f "$REPO_ROOT/kubernetes/audits/metrics_service.yaml"
# La imagen conserva el tag audits-api:local; se reinicia para que tome la nueva.
kubectl -n "$NS" rollout restart deployment audits-api
kubectl -n "$NS" rollout status deployment audits-api --timeout=180s

# --- 3. Prometheus + Grafana ---------------------------------------------------
paso "Aplicando Prometheus y Grafana en $NS"
kubectl apply -f "$REPO_ROOT/kubernetes/monitoring_tools.yaml" -n "$NS"
kubectl -n "$NS" rollout restart deployment prometheus grafana
kubectl -n "$NS" rollout status deployment prometheus --timeout=180s
kubectl -n "$NS" rollout status deployment grafana --timeout=180s

# --- 4. Dashboard y alertas ---------------------------------------------------
# (Juan Felipe, proyecto final) La importación vive en un solo script; el tráfico de
# prueba del Proyecto 2 usaba el CRUD anterior sin autenticación y ya no aplica.
paso "Importando dashboard y alertas de Auditorías"
bash "$REPO_ROOT/kubernetes/audits/importar_dashboard_audits.sh"

paso "Listo"
echo "Tráfico con datos de negocio: simuladores (backend/audits/docs/integracion.md) o k6 (backend/audits/carga/README.md)."
echo "Guía de observabilidad: backend/audits/docs/observabilidad.md"

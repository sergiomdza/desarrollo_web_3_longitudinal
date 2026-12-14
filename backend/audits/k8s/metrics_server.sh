#!/usr/bin/env bash
# Excepción TLS limitada a Kind, requerida por el enunciado; nunca producción.
set -euo pipefail
CTX="${1:?Uso: metrics_server.sh kind-audits-NOMBRE}"
[[ "$CTX" == kind-audits-* ]] || { echo "Solo clúster Kind aislado audits-*" >&2; exit 2; }
DIR="$(cd "$(dirname "$0")" && pwd)"
kubectl --context "$CTX" apply -f "$DIR/metrics-server.yaml"
kubectl --context "$CTX" -n kube-system patch deployment metrics-server --type=json -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
# La probe de 1 s del upstream causó reinicios bajo contención del host de 8 GiB.
kubectl --context "$CTX" -n kube-system patch deployment metrics-server --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"metrics-server","livenessProbe":{"timeoutSeconds":5,"failureThreshold":6},"readinessProbe":{"timeoutSeconds":5,"failureThreshold":6}}]}}}}'
kubectl --context "$CTX" -n kube-system rollout status deployment/metrics-server --timeout=240s
kubectl --context "$CTX" wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=180s

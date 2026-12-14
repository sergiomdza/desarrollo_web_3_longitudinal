#!/usr/bin/env bash
# Reutiliza los manifiestos del stack de Juan Felipe; no los modifica.
set -euo pipefail
CTX="${1:?Contexto Kind}"; [[ "$CTX" == kind-audits-* ]] || exit 2
DIR="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$DIR/../../.." && pwd)"
for app in prometheus grafana loki alloy; do
  otros="$(kubectl --context "$CTX" get deploy -A -l "app=$app" -o jsonpath='{range .items[*]}{.metadata.namespace}{"\n"}{end}' | grep -vx proyecto-final || true)"
  [[ -z "$otros" ]] || { echo "Reutilizar $app existente en $otros; no duplicar" >&2; exit 1; }
done
kubectl --context "$CTX" apply -n proyecto-final -f "$ROOT/kubernetes/monitoring_tools.yaml"
kubectl --context "$CTX" apply -f "$ROOT/kubernetes/logging.yaml"
kubectl --context "$CTX" apply -f "$ROOT/kubernetes/audits/observabilidad/alloy-simuladores.yaml"
for app in prometheus grafana loki alloy; do
  kubectl --context "$CTX" -n proyecto-final rollout status "deployment/$app" --timeout=240s
done

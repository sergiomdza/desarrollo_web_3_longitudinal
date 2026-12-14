#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
NAME="${KIND_CLUSTER_NAME:-audits-juan-ake}"
[[ "$NAME" == audits-* ]] || { echo "El nombre de prueba debe empezar por audits-" >&2; exit 2; }
STATE="${AUDITS_STATE_DIR:-${TMPDIR:-/tmp}/$NAME}"
mkdir -p "$STATE"; chmod 700 "$STATE"
if kind get clusters | grep -qx "$NAME"; then
  echo "Se conserva el clúster existente $NAME; no se borra ni reinicializa."
else
  kind create cluster --name "$NAME" --config "$DIR/kind.yaml" --image "${KIND_NODE_IMAGE:-kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed}" --kubeconfig "$STATE/kubeconfig" --wait 180s
fi
kind get kubeconfig --name "$NAME" > "$STATE/kubeconfig"
chmod 600 "$STATE/kubeconfig"
echo "Contexto: kind-$NAME. Kubeconfig: $STATE/kubeconfig. No cambia el contexto de tu kubeconfig habitual."

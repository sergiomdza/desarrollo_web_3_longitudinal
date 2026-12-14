#!/usr/bin/env bash
# Fija en los manifiestos la imagen que publicó el pipeline para un commit.
#   ./k8s/fijar_imagen.sh            # el commit actual (HEAD)
#   ./k8s/fijar_imagen.sh <sha>      # otro commit
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

SHA="$(git rev-parse --verify "${1:-HEAD}^{commit}")"
REPO="sergiomdza/desarrollo_web_3_longitudinal-reports"

TOKEN="$(curl -fsS "https://ghcr.io/token?scope=repository:$REPO:pull" | sed 's/.*"token":"\([^"]*\)".*/\1/')"
ACEPTA="application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json"
if ! curl -fsS -o /dev/null -H "Authorization: Bearer $TOKEN" -H "Accept: $ACEPTA" \
  "https://ghcr.io/v2/$REPO/manifests/$SHA"; then
  echo "No existe ghcr.io/$REPO:$SHA. ¿Ya terminó en verde el pipeline de ese commit?" >&2
  exit 1
fi

for archivo in deployment.yaml semilla.yaml; do
  sed -i.bak -E "s#(image: ghcr.io/$REPO:).*#\1$SHA#" "$archivo" && rm "$archivo.bak"
done
echo "Manifiestos fijados a $SHA"

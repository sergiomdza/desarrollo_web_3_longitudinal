#!/usr/bin/env bash
# =============================================================================
# Pone en el Deployment la etiqueta (SHA corto) de la imagen que publicó el
# pipeline, después de verificar que de verdad existe en GHCR.
#
# Uso:
#   bash backend/products/k8s/actualizar_imagen.sh            # la del último commit de código
#   bash backend/products/k8s/actualizar_imagen.sh a1b2c3d    # una etiqueta concreta
#   bash backend/products/k8s/actualizar_imagen.sh --aplicar  # además, la despliega en el cluster
#
# Flujo normal:
#   1. push de un cambio en backend/products -> el pipeline publica
#      ghcr.io/sergiomdza/categorias-ubicaciones:<sha7 de ese commit>
#   2. este script cambia la línea `image:` de backend_deployment.yaml
#   3. commit y push de ese cambio ("Despliega la imagen <sha7>")
#
# Por qué no lo hace el pipeline solo: tendría que hacer commits a la rama
# mientras los demás también suben cambios. Así queda en el historial quién
# desplegó qué versión y cuándo.
# =============================================================================
set -euo pipefail

REPO_IMAGEN="sergiomdza/categorias-ubicaciones"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ="$(cd "$DIR/../../.." && pwd)"
RAMA="${RAMA:-equipo_2_final}"
DEPLOYMENT="$DIR/backend_deployment.yaml"

APLICAR=0
TAG=""
for arg in "$@"; do
  case "$arg" in
    --aplicar) APLICAR=1 ;;
    *) TAG="$arg" ;;
  esac
done

if [ -z "$TAG" ]; then
  git -C "$RAIZ" fetch --quiet origin "$RAMA"
  # Último commit que cambió el código (no los manifiestos de k8s/): es el que
  # el pipeline construyó. Excluir k8s/ evita que el propio commit de este
  # script se vuelva "la imagen más nueva".
  COMMIT="$(git -C "$RAIZ" log -1 --format=%H "origin/$RAMA" -- \
    backend/products ':(exclude)backend/products/k8s' \
    .github/workflows/categorias_ubicaciones_build_image.yaml)"
  [ -n "$COMMIT" ] || { echo "No encontré commits de backend/products en origin/$RAMA"; exit 1; }
  TAG="$(printf '%s' "$COMMIT" | cut -c1-7)"
  echo "Último commit de código en origin/$RAMA: $(git -C "$RAIZ" log -1 --format='%h %s' "$COMMIT")"
fi

echo "==> Verificando que ghcr.io/$REPO_IMAGEN:$TAG exista..."
TOKEN="$(curl -sS "https://ghcr.io/token?scope=repository:$REPO_IMAGEN:pull" \
  | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')"
CODIGO="$(curl -s -o /dev/null -w '%{http_code}' -I \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json' \
  "https://ghcr.io/v2/$REPO_IMAGEN/manifests/$TAG")"
case "$CODIGO" in
  200) echo "✅ Existe." ;;
  404)
    echo "❌ No existe esa etiqueta. ¿Terminó bien el pipeline de ese commit?"
    echo "   Revisa la pestaña Actions del repositorio: si falló algún paso, la imagen no se publica."
    exit 1 ;;
  401 | 403)
    echo "❌ GHCR no deja descargarla sin credenciales: el paquete es privado."
    echo "   El dueño del repo (sergiomdza) debe hacerlo público: GitHub -> Packages ->"
    echo "   categorias-ubicaciones -> Package settings -> Change visibility -> Public."
    exit 1 ;;
  *) echo "❌ GHCR respondió HTTP $CODIGO"; exit 1 ;;
esac

# sed -i distinto en macOS y Linux: se escribe a un temporal y se reemplaza
sed "s#image: ghcr.io/$REPO_IMAGEN:.*#image: ghcr.io/$REPO_IMAGEN:$TAG#" "$DEPLOYMENT" > "$DEPLOYMENT.tmp"
cat "$DEPLOYMENT.tmp" > "$DEPLOYMENT"
rm -f "$DEPLOYMENT.tmp"
echo "==> backend_deployment.yaml ahora usa: $(grep 'image:' "$DEPLOYMENT" | sed 's/^ *//')"

if [ "$APLICAR" = 1 ]; then
  echo "==> Desplegando en el cluster actual ($(kubectl config current-context))..."
  kubectl apply -f "$DEPLOYMENT"
  kubectl -n proyecto-final rollout status deploy/categorias-ubicaciones-api --timeout=300s
fi

cat <<EOF

Siguiente paso: commit y push de backend/products/k8s/backend_deployment.yaml
  Mensaje sugerido: "Despliega la imagen $TAG de Categorías & Ubicaciones"
EOF

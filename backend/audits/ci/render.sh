#!/usr/bin/env bash
# Renderiza los manifiestos de Auditorías con la imagen inmutable <repo>:<sha>.
#
#   bash backend/audits/ci/render.sh --sha <40 hex> [--perfil deploy|smoke] > audits.yaml
#
# deploy: manifiestos del módulo con la imagen publicada por CI (para Juan Ake).
# smoke:  los MISMOS manifiestos + Mongo desechable, namespace aislado y
#         imagePullPolicy Never (imagen candidata cargada en Kind, aún no publicada).
#
# No hay un segundo juego de manifiestos: la base es AUDITS_K8S_BASE (archivo o
# directorio con kustomization.yaml). Cuando los manifiestos finales vivan en
# backend/audits/k8s/. Esa es ahora la base por defecto; AUDITS_K8S_BASE permite
# seleccionar explícitamente otra revisión de la misma base durante una prueba.
set -euo pipefail

SHA=""
PERFIL="deploy"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --sha) SHA="${2:-}"; shift 2 ;;
    --perfil) PERFIL="${2:-}"; shift 2 ;;
    *) echo "Uso: $0 --sha <sha40> [--perfil deploy|smoke]" >&2; exit 2 ;;
  esac
done
if [[ ! "$SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "ERROR: --sha debe ser el SHA completo del commit (40 hex en minúsculas), no una etiqueta mutable" >&2
  exit 2
fi
[[ "$PERFIL" == "deploy" || "$PERFIL" == "smoke" ]] || { echo "ERROR: perfil desconocido: $PERFIL" >&2; exit 2; }

CI_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$CI_DIR/../../.." && pwd)"
AUDITS_K8S_BASE="${AUDITS_K8S_BASE:-backend/audits/k8s}"
[[ "$AUDITS_K8S_BASE" = /* ]] || AUDITS_K8S_BASE="$REPO_ROOT/$AUDITS_K8S_BASE"
[[ -e "$AUDITS_K8S_BASE" ]] || { echo "ERROR: no existe la base de manifiestos $AUDITS_K8S_BASE" >&2; exit 2; }
# Nombre de la imagen tal como aparece en la base y repositorio donde CI publica.
AUDITS_IMAGE_BASE_NAME="${AUDITS_IMAGE_BASE_NAME:-ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits}"
AUDITS_IMAGE_REPO="${AUDITS_IMAGE_REPO:-$AUDITS_IMAGE_BASE_NAME}"
SMOKE_NAMESPACE="${SMOKE_NAMESPACE:-audits-smoke}"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

{
  echo "apiVersion: kustomize.config.k8s.io/v1beta1"
  echo "kind: Kustomization"
  echo "resources:"
  if [[ -d "$AUDITS_K8S_BASE" ]]; then
    cp -R "$AUDITS_K8S_BASE" "$TMP/base"
    echo "  - base"
  else
    cp "$AUDITS_K8S_BASE" "$TMP/base.yaml"
    echo "  - base.yaml"
  fi
  if [[ "$PERFIL" == "smoke" ]]; then
    cp "$CI_DIR/smoke/namespace.yaml" "$CI_DIR/smoke/mongo.yaml" "$CI_DIR/smoke/patches.yaml" "$TMP/"
    echo "  - namespace.yaml"
    echo "  - mongo.yaml"
    echo "namespace: $SMOKE_NAMESPACE"
    echo "patches:"
    echo "  - path: patches.yaml"
    echo "    target: {kind: Deployment, name: audits-api}"
    echo "  # El Secret real de la base no se usa: el script de humo crea uno con credenciales aleatorias."
    echo "  - target: {kind: Secret}"
    echo "    patch: |-"
    echo "      \$patch: delete"
    echo "      apiVersion: v1"
    echo "      kind: Secret"
    echo "      metadata:"
    echo "        name: borrar"
  fi
  echo "images:"
  echo "  - name: $AUDITS_IMAGE_BASE_NAME"
  echo "    newName: $AUDITS_IMAGE_REPO"
  echo "    newTag: \"$SHA\""
} > "$TMP/kustomization.yaml"

kubectl kustomize --load-restrictor LoadRestrictionsNone "$TMP" > "$TMP/render.yaml"

# Garantía: toda imagen del módulo apunta al SHA pedido; nada de latest/rama.
esperada="image: $AUDITS_IMAGE_REPO:$SHA"
grep -q "$esperada" "$TMP/render.yaml" || { echo "ERROR: el render no contiene '$esperada' (¿AUDITS_IMAGE_BASE_NAME coincide con la base?)" >&2; exit 1; }
if grep -E "image: .*-audits(:|@)" "$TMP/render.yaml" | grep -vq "$esperada"; then
  echo "ERROR: quedó una imagen de Auditorías sin el SHA $SHA" >&2; exit 1
fi
cat "$TMP/render.yaml"

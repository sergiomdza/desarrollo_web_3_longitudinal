#!/usr/bin/env bash
# Trazabilidad del artefacto que se publica: el MISMO índice OCI multi-arquitectura
# que se construyó es el que Trivy escanea (por plataforma), el humo ejecuta (amd64)
# y CI publica sin reconstruir.
#
#   artefacto.sh separar  <oci.tar> <repo:sha> <dist_dir> <plataformas csv>
#       Extrae cada plataforma a <dist_dir>/audits-<arch>.tar (docker-archive con la
#       etiqueta repo:sha, para Trivy y Kind) y escribe <dist_dir>/artefacto.json con
#       el digest del índice, de cada manifiesto y de cada config. Falla si la copia
#       extraída no tiene la misma config (mismo image ID) que el índice.
#   artefacto.sh verificar-remoto <oci.tar> <repo:sha>
#       Comprueba que lo publicado en el registro tiene el mismo digest de índice.
#
# SKOPEO permite usar un contenedor localmente (ver docs/calidad_cicd.md).
set -euo pipefail
SKOPEO="${SKOPEO:-skopeo}"
sha256() { if command -v sha256sum >/dev/null; then sha256sum | cut -d' ' -f1; else shasum -a 256 | cut -d' ' -f1; fi; }

accion="${1:-}"
case "$accion" in
  separar)
    oci="$2"; ref="$3"; dist="$4"; plataformas="$5"
    mkdir -p "$dist"
    # El layout OCI es direccionado por contenido: cada blob se llama como su sha256.
    blob() { tar -xOf "$oci" "blobs/sha256/${1#sha256:}"; }
    verificar_blob() { [[ "sha256:$(blob "$1" | sha256)" == "$1" ]] || { echo "ERROR: blob $1 alterado" >&2; exit 1; }; }
    indice_digest="$(tar -xOf "$oci" index.json | jq -r '[.manifests[] | select(.mediaType=="application/vnd.oci.image.index.v1+json")] | if length==1 then .[0].digest else error("se esperaba un único índice multi-arquitectura") end')"
    verificar_blob "$indice_digest"
    indice="$(blob "$indice_digest")"
    entradas="[]"
    IFS=',' read -r -a lista <<<"$plataformas"
    for p in "${lista[@]}"; do
      arch="${p#linux/}"
      manifiesto_digest="$(jq -r --arg a "$arch" '[.manifests[] | select(.platform.os=="linux" and .platform.architecture==$a)] | if length==1 then .[0].digest else error("plataforma ausente o duplicada") end' <<<"$indice")"
      verificar_blob "$manifiesto_digest"
      config_digest="$(blob "$manifiesto_digest" | jq -r .config.digest)"
      verificar_blob "$config_digest"
      destino="$dist/audits-$arch.tar"
      rm -f "$destino"
      $SKOPEO --override-os linux --override-arch "$arch" copy --quiet "oci-archive:$oci" "docker-archive:$destino:$ref"
      extraida="sha256:$($SKOPEO inspect --config --raw "docker-archive:$destino" | sha256)"
      [[ "$extraida" == "$config_digest" ]] || { echo "ERROR: la copia $arch ($extraida) no es la imagen del índice ($config_digest)" >&2; exit 1; }
      entradas="$(jq --arg p "$p" --arg m "$manifiesto_digest" --arg c "$config_digest" --arg f "$(basename "$destino")" '. + [{plataforma:$p, manifiesto:$m, config_image_id:$c, archivo_escaneado:$f}]' <<<"$entradas")"
      echo "OK $p manifiesto=$manifiesto_digest image_id=$config_digest -> $destino"
    done
    jq -n --arg ref "$ref" --arg d "$indice_digest" --arg oci_sha "sha256:$(sha256 < "$oci")" --argjson e "$entradas" \
      '{imagen:$ref, indice_digest:$d, oci_tar_sha256:$oci_sha, plataformas:$e}' > "$dist/artefacto.json"
    cat "$dist/artefacto.json"
    ;;
  verificar-remoto)
    oci="$2"; ref="$3"
    local_d="$(tar -xOf "$oci" index.json | jq -r '.manifests[] | select(.mediaType=="application/vnd.oci.image.index.v1+json") | .digest')"
    remoto_d="sha256:$($SKOPEO inspect --raw "docker://$ref" | sha256)"
    echo "local=$local_d remoto=$remoto_d"
    [[ "$local_d" == "$remoto_d" ]] || { echo "ERROR: lo publicado no es el artefacto aprobado" >&2; exit 1; }
    ;;
  *) echo "Uso: $0 separar|verificar-remoto ..." >&2; exit 2 ;;
esac

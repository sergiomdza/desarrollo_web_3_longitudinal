#!/usr/bin/env bash
# Despliega los TRES emisores simulados en un cluster Kind de pruebas.
#
#   bash simuladores/k8s/desplegar.sh [--cluster NOMBRE] [--configurar-api-simulacion]
#
# Desde backend/audits. Requiere: docker, kind, kubectl, poetry y que audits-api
# (Juan Ake) ya esté desplegado en el namespace proyecto-final.
#
# 1. Genera claves/tokens de PRUEBA en simuladores/.secretos (si no existen).
# 2. Construye audits-simuladores:<sha> y la carga en Kind (no se publica en GHCR).
# 3. Crea los Secrets de tokens de cada simulador (nunca se versionan).
# 4. Con --configurar-api-simulacion: crea audits-auth-config con la clave PÚBLICA
#    del emisor de prueba y aplica el parche que la monta en audits-api. Solo para
#    el entorno aislado; NO usar en el despliegue normal.
# 5. Aplica simuladores.yaml con la imagen inmutable y espera a que estén listos.
set -euo pipefail

CLUSTER="${KIND_CLUSTER:-kind}"
NAMESPACE="proyecto-final"
CONFIGURAR_API=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --cluster) CLUSTER="${2:?}"; shift 2 ;;
    --configurar-api-simulacion) CONFIGURAR_API=1; shift ;;
    *) echo "Uso: $0 [--cluster NOMBRE] [--configurar-api-simulacion]" >&2; exit 2 ;;
  esac
done

DIR="$(cd "$(dirname "$0")" && pwd)"
MODULO="$(cd "$DIR/../.." && pwd)"
SECRETOS="$MODULO/simuladores/.secretos"
cd "$MODULO"

SHA="$(git rev-parse HEAD)"
# Cambios sin commit: se añade un hash del contenido para no reutilizar una etiqueta con otro código.
if ! git diff --quiet HEAD -- . ; then
  SHA="$SHA-local$(git diff HEAD -- . | sha256sum | cut -c1-8)"
fi
IMAGEN="audits-simuladores:$SHA"

if [[ ! -f "$SECRETOS/tokens-usuarios.json" ]]; then
  echo "== Generando claves y tokens de PRUEBA en $SECRETOS"
  poetry run python -m simuladores.tokens paquete --dir "$SECRETOS" > /dev/null
fi

echo "== Construyendo $IMAGEN"
docker build -q -f simuladores/Dockerfile -t "$IMAGEN" . > /dev/null
kind load docker-image "$IMAGEN" --name "$CLUSTER"

echo "== Secrets de tokens (contenido no impreso)"
for m in usuarios productos prestamos; do
  kubectl -n "$NAMESPACE" create secret generic "simulador-$m-tokens" \
    --from-file=tokens.json="$SECRETOS/tokens-$m.json" --dry-run=client -o yaml | kubectl apply -f - > /dev/null
done

if [[ "$CONFIGURAR_API" == 1 ]]; then
  echo "== audits-auth-config con el emisor SIMULADO (entorno aislado)"
  # shellcheck disable=SC1091
  source <(grep -E '^AUDITS_JWT_(ALGORITHM|ISSUER|AUDIENCE)=' "$SECRETOS/api.env")
  kubectl -n "$NAMESPACE" create configmap audits-auth-config \
    --from-literal=AUDITS_JWT_ALGORITHM="$AUDITS_JWT_ALGORITHM" \
    --from-literal=AUDITS_JWT_ISSUER="$AUDITS_JWT_ISSUER" \
    --from-literal=AUDITS_JWT_AUDIENCE="$AUDITS_JWT_AUDIENCE" \
    --from-file=AUDITS_JWT_PUBLIC_KEY="$SECRETOS/publica.pem" \
    --dry-run=client -o yaml | kubectl apply -f - > /dev/null
  kubectl -n "$NAMESPACE" patch deployment audits-api --type strategic \
    --patch-file "$DIR/patch-api-auth-simulacion.yaml"
  kubectl -n "$NAMESPACE" rollout restart deployment/audits-api
  kubectl -n "$NAMESPACE" rollout status deployment/audits-api --timeout=180s
fi

echo "== Aplicando simuladores con $IMAGEN"
sed "s#IMAGEN_SIMULADORES#$IMAGEN#g" "$DIR/simuladores.yaml" | kubectl apply -f -
for m in usuarios productos prestamos; do
  kubectl -n "$NAMESPACE" rollout restart "deployment/simulador-$m" > /dev/null
  kubectl -n "$NAMESPACE" rollout status "deployment/simulador-$m" --timeout=180s
done
echo "Listo. Escenarios: ver docs/integracion.md (port-forward + python -m simuladores.escenarios)."

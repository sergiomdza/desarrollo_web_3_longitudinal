#!/usr/bin/env bash
# Solo este módulo. Sin borrar PVC ni ejecutar seeds. Contexto explícito obligatorio.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
CTX=""; SHA=""; CANDIDATA=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --context) CTX="${2:?}"; shift 2;;
    --sha) SHA="${2:?}"; shift 2;;
    --candidata-local) CANDIDATA=1; shift;;
    *) echo "Uso: $0 --context kind-NOMBRE --sha SHA40 [--candidata-local]" >&2; exit 2;;
  esac
done
[[ "$CTX" == kind-* && "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "Se requieren contexto Kind explícito y SHA40" >&2; exit 2; }
REPO="${AUDITS_IMAGE_REPO:-ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits}"
REF="$REPO:$SHA"
# Validar la existencia de la versión ANTES de alterar el clúster.
if [[ "$CANDIDATA" == 1 ]]; then
  docker image inspect "$REF" >/dev/null
  kind load docker-image "$REF" --name "${CTX#kind-}"
else
  docker buildx imagetools inspect "$REF" >/dev/null
fi
K=(kubectl --context "$CTX" -n proyecto-final)
kubectl --context "$CTX" apply -f "$DIR/namespace.yaml"
# Crear ambas credenciales una vez. Nunca rotarlas silenciosamente en una base persistente.
if ! "${K[@]}" get secret audits-mongo-secret >/dev/null 2>&1; then
  if "${K[@]}" get secret audits-database-secret >/dev/null 2>&1; then
    echo "Secret parcial existente: detenerse y recuperar credenciales; no rotar Mongo" >&2; exit 1
  fi
  python3 - <<'SECRET' | "${K[@]}" create -f - >/dev/null
import json,secrets
user='audits';password=secrets.token_hex(24);ns='proyecto-final'
def obj(name,data):return {'apiVersion':'v1','kind':'Secret','metadata':{'name':name,'namespace':ns},'type':'Opaque','stringData':data}
print(json.dumps({'apiVersion':'v1','kind':'List','items':[
 obj('audits-mongo-secret',{'username':user,'password':password}),
 obj('audits-database-secret',{'MONGO_URI':f'mongodb://{user}:{password}@audits-mongo.{ns}.svc.cluster.local:27017/?authSource=admin'})]}))
SECRET
fi
"${K[@]}" get secret audits-database-secret >/dev/null
"${K[@]}" apply -f "$DIR/mongo.yaml"
"${K[@]}" rollout status statefulset/audits-mongo --timeout=240s
bash "$DIR/../ci/render.sh" --sha "$SHA" | "${K[@]}" apply -f -
"${K[@]}" rollout status deployment/audits-api --timeout=300s
"${K[@]}" exec deployment/audits-api -- python -m app.schema
printf 'Desplegado %s en %s. Autenticación real requiere audits-auth-config.\n' "$REF" "$CTX"

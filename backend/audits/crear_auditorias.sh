#!/usr/bin/env bash
# Prepara esquema e índices sin insertar, reemplazar ni eliminar auditorías.
# Local: configurar MONGO_URI/MONGO_DB/MONGO_COLLECTION y usar --local.
# Kubernetes: la API debe estar desplegada; se ejecuta en su contenedor Python.
set -euo pipefail

if [[ "${1:-}" == "--local" ]]; then
  cd "$(dirname "$0")"
  exec poetry run python -m app.schema
elif [[ $# -gt 0 ]]; then
  echo "Uso: $0 [--local]" >&2
  exit 2
fi

NAMESPACE="${NAMESPACE:-proyecto-final}"
AUDITS_DEPLOYMENT="${AUDITS_DEPLOYMENT:-audits-api}"
exec kubectl exec -n "$NAMESPACE" "deployment/$AUDITS_DEPLOYMENT" -- python -m app.schema

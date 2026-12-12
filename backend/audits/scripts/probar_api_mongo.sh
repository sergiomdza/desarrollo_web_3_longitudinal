#!/usr/bin/env bash
# Mongo efímero sin credenciales de producción ni volúmenes compartidos.
# Ejecutar desde cualquier carpeta; requiere Docker y Poetry instalados.
set -euo pipefail
cd "$(dirname "$0")/.."

AUDITS_TEST_IMAGE="${AUDITS_TEST_IMAGE:-mongo:7.0}"
AUDITS_TEST_CONTAINER="audits-tests-$(date +%s)-$$"
limpiar() {
  docker rm -f "$AUDITS_TEST_CONTAINER" >/dev/null 2>&1 || true
}
trap limpiar EXIT

docker run --detach --rm --name "$AUDITS_TEST_CONTAINER" \
  --publish 127.0.0.1::27017 "$AUDITS_TEST_IMAGE" --bind_ip_all >/dev/null
AUDITS_TEST_ADDRESS="$(docker port "$AUDITS_TEST_CONTAINER" 27017/tcp)"
export MONGO_TEST_URI="mongodb://${AUDITS_TEST_ADDRESS}"
# PyMongo espera la disponibilidad con un límite: no se necesitan sleeps fijos.
poetry run python - <<'PY'
import os
from pymongo import MongoClient
with MongoClient(os.environ['MONGO_TEST_URI'], serverSelectionTimeoutMS=20000) as client:
    client.admin.command('ping')
PY
poetry run pytest --cov=app --cov-report=term-missing --cov-report=xml --cov-fail-under=70 "$@"

#!/usr/bin/env bash
# Entrada compatible; la fuente de verdad está dentro del módulo.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
exec bash "$ROOT/backend/audits/k8s/desplegar.sh" "$@"

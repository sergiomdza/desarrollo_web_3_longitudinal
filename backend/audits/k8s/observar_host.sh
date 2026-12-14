#!/usr/bin/env bash
# Solo telemetría agregada; no lista procesos ni contenido de otras aplicaciones.
set -euo pipefail
OUT="${1:?Archivo de salida}"; VECES="${2:-240}"
for _ in $(seq 1 "$VECES"); do
  date -u +%FT%TZ
  if command -v memory_pressure >/dev/null; then memory_pressure -Q; sysctl vm.swapusage; fi
  sleep 5
done > "$OUT"

#!/usr/bin/env bash
set -euo pipefail
CTX="${1:?Contexto Kind}"; OUT="${2:?Archivo de muestras}"; VECES="${3:-60}"
for _ in $(seq 1 "$VECES"); do
  date -u +%FT%TZ
  kubectl --context "$CTX" -n proyecto-final top pods || true
  kubectl --context "$CTX" -n proyecto-final get hpa audits-api || true
  sleep 5
done > "$OUT"

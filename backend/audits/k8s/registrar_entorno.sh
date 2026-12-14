#!/usr/bin/env bash
set -euo pipefail
CTX="${1:?Contexto Kind}"; OUT="${2:?Carpeta de evidencia}"
mkdir -p "$OUT"
{
  date -u +%FT%TZ
  uname -smr
  if command -v sw_vers >/dev/null; then sw_vers; sysctl -n hw.model hw.physicalcpu hw.memsize; fi
  docker info --format 'Docker {{.ServerVersion}} CPU={{.NCPU}} RAM={{.MemTotal}} arquitectura={{.Architecture}}'
  kind version; kubectl version --client
  kubectl --context "$CTX" get nodes -o wide
  kubectl --context "$CTX" -n proyecto-final get deploy,statefulset,pods,hpa,pvc -o wide
  kubectl --context "$CTX" -n proyecto-final top pods || true
} > "$OUT/entorno.txt"
kubectl --context "$CTX" -n proyecto-final get deployment audits-api -o json > "$OUT/deployment.json"
# No recolectar Secrets ni describir procesos que puedan contener tokens.

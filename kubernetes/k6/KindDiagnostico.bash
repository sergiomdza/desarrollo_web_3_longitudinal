#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="${2:-once}"
INTERVAL="${3:-5}"
OUTPUT="${1:-$DIR/reportes/diagnostico-$(date -u +%Y%m%dT%H%M%SZ).log}"

if [[ "$MODE" != "once" && "$MODE" != "watch" ]]; then
  echo "Uso: bash $0 [archivo_salida] [once|watch] [intervalo_segundos]"
  exit 1
fi

if [[ ! "$INTERVAL" =~ ^[1-9][0-9]*$ ]]; then
  echo "El intervalo debe ser un entero positivo."
  exit 1
fi

mkdir -p "$(dirname "$OUTPUT")"

capturar_recursos() {
  echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  kubectl top pods -n proyecto-final --containers
  kubectl top nodes
}

if [[ "$MODE" == "once" ]]; then
  {
    echo "=== Especificaciones de host y clúster ==="
    sw_vers
    uname -a
    printf 'CPU host: '
    sysctl -n hw.ncpu
    printf 'Memoria host (bytes): '
    sysctl -n hw.memsize
    docker info --format 'Docker CPU={{.NCPU}} RAM={{.MemTotal}} bytes'
    kind version
    kubectl version --client
    kubectl get nodes -o wide
    echo "=== Recursos actuales ==="
    capturar_recursos
  } | tee "$OUTPUT"
else
  trap 'exit 0' INT TERM
  while true; do
    capturar_recursos | tee -a "$OUTPUT"
    sleep "$INTERVAL"
  done
fi

echo "Evidencia guardada en: $OUTPUT"

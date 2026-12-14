#!/usr/bin/env bash
# Corre una prueba de k6 dentro del cluster y guarda su evidencia en carga/resultados/<nombre>/
#
#   ./carga/correr.sh carga              [nombre]   50 VUs, verifica los SLOs (8.5 min)
#   ./carga/correr.sh estres             [nombre]   escalones de 50 a 200 VUs (6 min)
#   ./carga/correr.sh dependencia_caida  [nombre]   tira Préstamos a media prueba (55 s)
#   ./carga/correr.sh actualizacion      [nombre]   cambia la imagen a media prueba (2 min);
#                                                   IMAGEN=<imagen nueva>, o reinicia los pods
#
# Guarda: k6.txt (resumen), recursos.csv (CPU y memoria cada 10 s) y hpa.csv (réplicas).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

PRUEBA="${1:?Uso: correr.sh carga|estres|dependencia_caida|actualizacion [nombre]}"
SALIDA="resultados/${2:-$PRUEBA}"
[ -f "$PRUEBA.js" ] || { echo "No existe $PRUEBA.js" >&2; exit 1; }
k() { kubectl --context "kind-${CLUSTER:-web3}" -n proyecto-final "$@"; }

# Auditoría no participa en estas peticiones: se apaga para dejarle memoria a lo que se mide.
k scale deploy/audits-api --replicas=0 >/dev/null
alfinal() {
  k scale deploy/audits-api --replicas=1 >/dev/null
  # Pase lo que pase, la dependencia queda arriba al terminar.
  [ "$PRUEBA" != dependencia_caida ] || k scale deploy/requests-backend --replicas=1 >/dev/null
}
trap alfinal EXIT

mkdir -p "$SALIDA"
k create configmap k6-reportes --from-file=comun.js --from-file="$PRUEBA.js" --dry-run=client -o yaml | k apply -f - >/dev/null
k delete job k6-reportes --ignore-not-found >/dev/null
sed "s/PRUEBA/$PRUEBA/" job.yaml | k apply -f - >/dev/null
k wait --for=jsonpath='{.status.ready}'=1 job/k6-reportes --timeout=180s >/dev/null

echo "hora,pod,cpu_millicores,memoria_mi" >"$SALIDA/recursos.csv"
echo "hora,cpu_vs_objetivo,replicas" >"$SALIDA/hpa.csv"
INICIO=$SECONDS
CAMBIO=no
echo "Corriendo $PRUEBA desde $(date '+%H:%M:%S')"
while [ -z "$(k get job k6-reportes -o jsonpath='{.status.conditions[*].type}')" ]; do
  HORA="$(date '+%H:%M:%S')"
  k top pods --no-headers 2>/dev/null | awk -v h="$HORA" '{gsub("m","",$2); gsub("Mi","",$3); print h","$1","$2","$3}' >>"$SALIDA/recursos.csv" || true
  k get hpa reportes-backend --no-headers 2>/dev/null | awk -v h="$HORA" '{print h","$3" "$4","$7}' >>"$SALIDA/hpa.csv" || true
  T=$((SECONDS - INICIO))
  if [ "$PRUEBA" = actualizacion ] && [ $CAMBIO = no ] && [ $T -ge 30 ]; then
    if [ -n "${IMAGEN:-}" ]; then
      k set image deploy/reportes-backend "reportes-backend=$IMAGEN"
    else
      k rollout restart deploy/reportes-backend
    fi
    k rollout status deploy/reportes-backend --timeout=90s | tee "$SALIDA/rollout.txt"
    CAMBIO=hecho
  elif [ "$PRUEBA" = dependencia_caida ]; then
    if [ $CAMBIO = no ] && [ $T -ge 12 ]; then
      k scale deploy/requests-backend --replicas=0
      echo "$HORA Préstamos a 0 réplicas" | tee "$SALIDA/eventos.txt"
      CAMBIO=si
    elif [ $CAMBIO = si ] && [ $T -ge 32 ]; then
      k scale deploy/requests-backend --replicas=1
      echo "$HORA Préstamos de vuelta a 1 réplica" | tee -a "$SALIDA/eventos.txt"
      CAMBIO=recuperada
    fi
  fi
  sleep 10
done
k logs job/k6-reportes | grep -v 'level=warning' | tee "$SALIDA/k6.txt"
echo "Evidencia en carga/$SALIDA"

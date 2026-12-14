#!/usr/bin/env bash
# =============================================================================
# Equipo 6 - Prueba de carga k6 dentro del cluster Kind (equivalente de
# correr_carga.ps1 para macOS / Linux). Guarda la evidencia en
# carga/resultados/<modo>-<fecha>/ (k6.txt, resumen.json, top_pods.txt,
# hpa.txt, eventos.txt, maquina.txt).
#
# Uso:
#   bash backend/notifications/carga/correr_carga.sh                 # modo carga (30 VUs)
#   MODO=estres bash backend/notifications/carga/correr_carga.sh     # escalones 10..150 VUs
#   MODO=caida USUARIOS_CAIDO=1 bash backend/notifications/carga/correr_carga.sh
#   VUS=50 bash backend/notifications/carga/correr_carga.sh
#   MODO=estres ESCALONES=200,300,400 bash backend/notifications/carga/correr_carga.sh
# =============================================================================
set -uo pipefail
NS=proyecto-final
MODO="${MODO:-carga}"
VUS="${VUS:-0}"
USUARIOS_CAIDO="${USUARIOS_CAIDO:-0}"
DIR="$(cd "$(dirname "$0")" && pwd)"
OUT="$DIR/resultados/${MODO}${ETIQUETA:+-$ETIQUETA}-$(date +%Y%m%d-%H%M%S)"
JOB="k6-notificaciones-$MODO"
mkdir -p "$OUT"
evento() { echo "$(date +%H:%M:%S)  $*" | tee -a "$OUT/eventos.txt"; }

{
  echo "Fecha:          $(date '+%Y-%m-%d %H:%M')"
  if [ "$(uname)" = Darwin ]; then
    echo "CPU:            $(sysctl -n machdep.cpu.brand_string) ($(sysctl -n hw.physicalcpu) núcleos / $(sysctl -n hw.logicalcpu) hilos)"
    echo "RAM:            $(( $(sysctl -n hw.memsize) / 1073741824 )) GB"
    echo "Sistema:        macOS $(sw_vers -productVersion)"
  else
    echo "CPU:            $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | xargs) ($(nproc) hilos)"
    echo "RAM:            $(free -g | awk '/Mem:/{print $2}') GB"
    echo "Sistema:        $(uname -sr)"
  fi
  echo "Docker:         $(docker info --format '{{.NCPU}} CPUs y {{.MemTotal}} bytes asignados')"
  echo "Kubernetes:     Kind $(kubectl version -o json 2>/dev/null | grep -m1 gitVersion | tail -1)"
  echo "Prueba:         modo=$MODO vus=$VUS usuariosCaido=$USUARIOS_CAIDO"
} | tee "$OUT/maquina.txt"

kubectl -n "$NS" delete job "$JOB" --ignore-not-found >/dev/null
kubectl -n "$NS" create configmap k6-notificaciones --from-file=carga.js="$DIR/carga.js" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
VUS_ENV=""; [ "$VUS" -gt 0 ] && VUS_ENV="            - { name: VUS, value: \"$VUS\" }"
[ -n "${ESCALONES:-}" ] && VUS_ENV="$VUS_ENV
            - { name: ESCALONES, value: \"$ESCALONES\" }"
kubectl apply -f - <<EOF
apiVersion: batch/v1
kind: Job
metadata: { name: $JOB, namespace: $NS, labels: { app: k6-notificaciones } }
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 3600
  template:
    metadata: { labels: { app: k6-notificaciones } }
    spec:
      restartPolicy: Never
      containers:
        - name: k6
          image: grafana/k6:1.8.3
          args: ["run", "--quiet", "/scripts/carga.js"]
          env:
            - { name: MODO, value: "$MODO" }
$VUS_ENV
            - { name: BASE_URL, value: "http://notificaciones.proyecto-final.svc.cluster.local" }
            - { name: USERS_URL, value: "http://users-service.proyecto-final.svc.cluster.local:8000" }
          resources: { requests: { cpu: 250m, memory: 128Mi }, limits: { memory: 1Gi } }
          volumeMounts: [ { name: scripts, mountPath: /scripts } ]
      volumes: [ { name: scripts, configMap: { name: k6-notificaciones } } ]
EOF
evento "Inicio de la prueba ($MODO)"
INICIO=$(date +%s); CAIDO=0; RECUP=0
while true; do
  ESTADO="$(kubectl -n "$NS" get job "$JOB" -o jsonpath='{.status.succeeded}{.status.failed}')"
  T=$(( $(date +%s) - INICIO ))
  { echo "--- $(date +%H:%M:%S) (t=${T}s)"; kubectl -n "$NS" top pods -l 'app in (notifications-backend,users-backend,mongo)' --no-headers 2>/dev/null; } >> "$OUT/top_pods.txt"
  echo "$(date +%H:%M:%S) t=${T}s  $(kubectl -n "$NS" get hpa notificaciones --no-headers 2>/dev/null)" >> "$OUT/hpa.txt"
  if [ "$USUARIOS_CAIDO" = 1 ] && [ $CAIDO = 0 ] && [ $T -ge 90 ]; then
    kubectl -n "$NS" scale deployment backend --replicas=0 >/dev/null; evento 'Usuarios escalado a 0 réplicas'; CAIDO=1; fi
  if [ "$USUARIOS_CAIDO" = 1 ] && [ $CAIDO = 1 ] && [ $RECUP = 0 ] && [ $T -ge 330 ]; then
    kubectl -n "$NS" scale deployment backend --replicas=2 >/dev/null; evento 'Usuarios escalado de vuelta a 2 réplicas'; RECUP=1; fi
  [ -n "$ESTADO" ] && break
  sleep 10
done
evento 'Fin de la prueba'
kubectl -n "$NS" logs "job/$JOB" > "$OUT/k6_completo.txt" 2>&1
sed -n '/===RESUMEN_JSON_INICIO===/q;p' "$OUT/k6_completo.txt" > "$OUT/k6.txt"
sed -n '/===RESUMEN_JSON_INICIO===/,/===RESUMEN_JSON_FIN===/p' "$OUT/k6_completo.txt" | sed '1d;$d' > "$OUT/resumen.json"
rm -f "$OUT/k6_completo.txt"
tail -60 "$OUT/k6.txt"
echo "Evidencia guardada en: $OUT"

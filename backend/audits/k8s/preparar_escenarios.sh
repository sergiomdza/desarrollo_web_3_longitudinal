#!/usr/bin/env bash
# Cliente de escenarios de Kevin, dentro del clúster. No contiene clave privada.
set -euo pipefail
CTX="${1:?Contexto aislado}"; SHA="${2:?SHA de simuladores}"
[[ "$CTX" == kind-audits-* && "$SHA" =~ ^[0-9a-f]{40}$ ]] || exit 2
STATE="${AUDITS_STATE_DIR:-${TMPDIR:-/tmp}/${CTX#kind-}}"
K=(kubectl --context "$CTX" -n proyecto-final)
ARGS=()
for name in tokens-negativos tokens-lector tokens-usuarios tokens-productos tokens-prestamos; do
  ARGS+=(--from-file="$name.json=$STATE/secretos/$name.json")
done
"${K[@]}" create secret generic audits-escenarios "${ARGS[@]}" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
cat <<YAML | "${K[@]}" apply -f -
apiVersion: v1
kind: Pod
metadata: {name: audits-escenarios, labels: {app: audits-escenarios, tipo: prueba}}
spec:
  containers:
    - name: escenarios
      image: audits-simuladores:$SHA
      imagePullPolicy: Never
      command: ["python", "-c", "import time; time.sleep(86400)"]
      resources:
        requests: {cpu: 50m, memory: 64Mi}
        limits: {cpu: 500m, memory: 192Mi}
      env:
        - {name: SECRETOS_DIR, value: /secretos}
        - {name: AUDITORIAS_URL, value: "http://audits-service.proyecto-final.svc.cluster.local:8001"}
        - {name: SIM_USUARIOS_URL, value: "http://simulador-usuarios.proyecto-final.svc.cluster.local:8080"}
        - {name: SIM_PRODUCTOS_URL, value: "http://simulador-productos.proyecto-final.svc.cluster.local:8080"}
        - {name: SIM_PRESTAMOS_URL, value: "http://simulador-prestamos.proyecto-final.svc.cluster.local:8080"}
      volumeMounts: [{name: tokens, mountPath: /secretos, readOnly: true}]
  volumes:
    - name: tokens
      secret: {secretName: audits-escenarios}
YAML
"${K[@]}" wait --for=condition=Ready pod/audits-escenarios --timeout=180s

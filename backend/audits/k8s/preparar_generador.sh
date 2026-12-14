#!/usr/bin/env bash
set -euo pipefail
CTX="${1:?Contexto aislado}"; REF="${2:?Imagen API por SHA}"; STATE="${AUDITS_STATE_DIR:-${TMPDIR:-/tmp}/${CTX#kind-}}"
[[ "$CTX" == kind-audits-* ]] || exit 2
DIR="$(cd "$(dirname "$0")" && pwd)"
K=(kubectl --context "$CTX" -n proyecto-final)
"${K[@]}" create secret generic audits-prueba-credenciales --from-file=credenciales.json="$STATE/secretos/credenciales.json" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
"${K[@]}" create configmap audits-trafico --from-file=trafico.py="$DIR/trafico.py" --from-file=datos_prueba.py="$DIR/datos_prueba.py" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
cat <<YAML | "${K[@]}" apply -f -
apiVersion: v1
kind: Pod
metadata: {name: audits-generador, labels: {app: audits-generador, tipo: prueba}}
spec:
  containers:
    - name: generador
      image: $REF
      imagePullPolicy: IfNotPresent
      command: ["python", "-c", "import time; time.sleep(86400)"]
      resources:
        requests: {cpu: 100m, memory: 64Mi}
        limits: {cpu: "2", memory: 256Mi}
      env: [{name: PYTHONPATH, value: /app}]
      volumeMounts:
        - {name: credenciales, mountPath: /secretos, readOnly: true}
        - {name: scripts, mountPath: /scripts, readOnly: true}
  volumes:
    - name: credenciales
      secret: {secretName: audits-prueba-credenciales}
    - name: scripts
      configMap: {name: audits-trafico}
YAML
"${K[@]}" wait --for=condition=Ready pod/audits-generador --timeout=180s

#!/usr/bin/env bash
# Configura exclusivamente los emisores SIMULADOS de Kevin en un Kind aislado.
set -euo pipefail
CTX="${1:?Uso: demo.sh kind-audits-NOMBRE IMAGEN_CANDIDATA_SHA40}"
REF="${2:?Indicar imagen candidata o publicada por SHA}"
[[ "$CTX" == kind-audits-* && "${REF##*:}" =~ ^[0-9a-f]{40}$ ]] || { echo "Contexto/imagen de prueba inválido" >&2; exit 2; }
DIR="$(cd "$(dirname "$0")" && pwd)"; MOD="$(cd "$DIR/.." && pwd)"
STATE="${AUDITS_STATE_DIR:-${TMPDIR:-/tmp}/${CTX#kind-}}"
mkdir -p "$STATE/secretos"; chmod 700 "$STATE/secretos"
# Reutiliza el emisor de Kevin. Nada se genera en Git ni en la imagen.
docker run --rm -v "$MOD:/app:ro" -v "$STATE/secretos:/secretos" --entrypoint python "$REF" -m simuladores.tokens paquete --dir /secretos --vida 86400 >/dev/null
K=(kubectl --context "$CTX" -n proyecto-final)
"${K[@]}" create configmap audits-auth-config --from-literal=AUDITS_JWT_ALGORITHM=RS256 --from-literal=AUDITS_JWT_ISSUER=urn:equipo1:simulacion:emisor-tokens-pruebas --from-literal=AUDITS_JWT_AUDIENCE=auditorias --from-file=AUDITS_JWT_PUBLIC_KEY="$STATE/secretos/publica.pem" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
"${K[@]}" rollout restart deployment/audits-api
"${K[@]}" rollout status deployment/audits-api --timeout=240s
SIM="audits-simuladores:${REF##*:}"
docker build -t "$SIM" -f "$MOD/simuladores/Dockerfile" "$MOD"
kind load docker-image "$SIM" --name "${CTX#kind-}"
for m in usuarios productos prestamos; do
  "${K[@]}" create secret generic "simulador-$m-tokens" --from-file=tokens.json="$STATE/secretos/tokens-$m.json" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
done
sed "s#IMAGEN_SIMULADORES#$SIM#g" "$MOD/simuladores/k8s/simuladores.yaml" | "${K[@]}" apply -f -
for m in usuarios productos prestamos; do "${K[@]}" rollout restart "deployment/simulador-$m"; "${K[@]}" rollout status "deployment/simulador-$m" --timeout=240s; done
echo "Demo aislada lista; credenciales temporales en $STATE/secretos (no versionar)."

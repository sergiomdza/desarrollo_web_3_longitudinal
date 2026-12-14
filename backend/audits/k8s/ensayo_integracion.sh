#!/usr/bin/env bash
set -euo pipefail
CTX="${1:?Contexto aislado}"; OUT="${2:?Carpeta de evidencia}"
[[ "$CTX" == kind-audits-* ]] || exit 2
mkdir -p "$OUT"; K=(kubectl --context "$CTX" -n proyecto-final)
ORIGINAL="$("${K[@]}" get deployment audits-api -o jsonpath='{.spec.replicas}')"
TIENE_HPA=0
if "${K[@]}" get hpa audits-api -o json > "$OUT/hpa-previo.json" 2>/dev/null; then TIENE_HPA=1; fi
restore() {
  "${K[@]}" scale deployment audits-api --replicas="$ORIGINAL" >/dev/null
  if [[ "$TIENE_HPA" == 1 ]]; then
    python3 - "$OUT/hpa-previo.json" <<'RESTORE' | "${K[@]}" apply -f - >/dev/null
import json,sys
obj=json.load(open(sys.argv[1]));obj.pop('status',None)
obj['metadata']={k:v for k,v in obj['metadata'].items() if k in {'name','namespace','labels','annotations'}}
obj['metadata'].get('annotations',{}).pop('kubectl.kubernetes.io/last-applied-configuration',None)
print(json.dumps(obj))
RESTORE
  fi
}
trap restore EXIT
escenario() {
  date -u +%FT%TZ >> "$OUT/tiempos.txt"
  "${K[@]}" exec audits-escenarios -- python -m simuladores.escenarios "$1" --salida "/tmp/$1.json" > "$OUT/$1.log"
  "${K[@]}" exec audits-escenarios -- cat "/tmp/$1.json" > "$OUT/$1.json"
}
escenario normal
"${K[@]}" delete hpa audits-api --ignore-not-found
"${K[@]}" scale deployment audits-api --replicas=0
"${K[@]}" rollout status deployment/audits-api --timeout=120s
sleep 10
escenario caida
"${K[@]}" scale deployment audits-api --replicas="$ORIGINAL"
"${K[@]}" rollout status deployment/audits-api --timeout=240s
escenario recuperacion

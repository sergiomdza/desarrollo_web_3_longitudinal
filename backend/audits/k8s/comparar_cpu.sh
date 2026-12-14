#!/usr/bin/env bash
# Comparación de lectura sobre el MISMO dataset: solo cambia el límite CPU de API.
set -euo pipefail
CTX="${1:?Contexto Kind aislado}"; OUT="${2:?Carpeta de evidencia}"
[[ "$CTX" == kind-audits-* ]] || exit 2
mkdir -p "$OUT"
K=(kubectl --context "$CTX" -n proyecto-final)
REPLICAS="$("${K[@]}" get deployment audits-api -o jsonpath='{.spec.replicas}')"
restore() {
  "${K[@]}" patch deployment audits-api --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"audits-api","resources":{"limits":{"cpu":"500m"}}}]}}}}' >/dev/null
  "${K[@]}" scale deployment audits-api --replicas="$REPLICAS" >/dev/null
  "${K[@]}" apply -f "$(dirname "$0")/hpa.yaml" >/dev/null
}
trap restore EXIT
"${K[@]}" delete hpa audits-api --ignore-not-found
"${K[@]}" scale deployment/audits-api --replicas=2
for etapa in antes despues; do
  cpu="${ANTES_CPU:-100m}"; [[ "$etapa" == despues ]] && cpu="${DESPUES_CPU:-500m}"
  "${K[@]}" patch deployment audits-api --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"audits-api","resources":{"limits":{"cpu":"'"$cpu"'"}}}]}}}}'
  "${K[@]}" rollout status deployment/audits-api --timeout=240s
  # Mismo calentamiento, concurrencia y duración en ambos lados.
  "${K[@]}" exec audits-generador -- python /scripts/trafico.py --seconds 10 --workers 16 > "$OUT/$etapa-calentamiento.json"
  "${K[@]}" get deploy audits-api -o json > "$OUT/$etapa-deployment.json"
  "${K[@]}" exec audits-generador -- python -c 'import json,urllib.request; c=json.load(open("/secretos/credenciales.json")); r=urllib.request.Request("http://audits-service.proyecto-final.svc.cluster.local:8001/auditorias?limit=1",headers={"Authorization":"Bearer "+c["lectores"][0]["token"]}); print(json.load(urllib.request.urlopen(r))["total"])' > "$OUT/$etapa-documentos.txt"
  for p in $("${K[@]}" get pods -l app=audits-api -o jsonpath='{.items[*].metadata.name}'); do
    "${K[@]}" exec "$p" -- cat /sys/fs/cgroup/cpu.stat > "$OUT/$etapa-$p-cpu-inicial.txt"
  done
  "${K[@]}" exec audits-generador -- python /scripts/trafico.py --seconds 45 --workers 16 > "$OUT/$etapa-resumen.json" & PID=$!
  for _ in $(seq 1 9); do date -u +%FT%TZ; "${K[@]}" top pods; sleep 5; done > "$OUT/$etapa-recursos.txt"
  wait "$PID"
  "${K[@]}" exec audits-generador -- cat /tmp/trafico.jsonl > "$OUT/$etapa-peticiones.jsonl"
  for p in $("${K[@]}" get pods -l app=audits-api -o jsonpath='{.items[*].metadata.name}'); do
    "${K[@]}" exec "$p" -- cat /sys/fs/cgroup/cpu.stat > "$OUT/$etapa-$p-cpu-final.txt"
  done
done
cmp "$OUT/antes-documentos.txt" "$OUT/despues-documentos.txt"

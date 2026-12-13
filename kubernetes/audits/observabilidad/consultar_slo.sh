#!/usr/bin/env bash
# =============================================================================
# Consulta reproducible de los SLO de Auditorías en Prometheus para una VENTANA FIJA
# (p. ej. la fase sostenida de una corrida k6). Responsable: Juan Felipe.
#
# Uso (desde la raíz del repositorio):
#   bash kubernetes/audits/observabilidad/consultar_slo.sh <inicio UTC> <fin UTC> [salida.md]
#   ej.: ... consultar_slo.sh 2026-12-15T18:03:00Z 2026-12-15T18:13:00Z
#
# Toma inicio/fin de resumen.json de k6 (fase sostenida). Evalúa en el instante <fin>
# con un rango [fin - inicio], así el resultado no depende de la hora en que se consulta
# ni de lo que muestre un panel. Lado SERVIDOR: complementa (no sustituye) la medición de
# cliente de k6, que es la formal según carga/slo/slos-v*.json.
#
# Fórmulas (todas con app="audits-api"):
#   p95 negocio = histogram_quantile(0.95, sum by (le) (increase(bucket{handler negocio}[V])))
#                 -> buckets de TODAS las réplicas sumados antes del cuantil
#   % <= 300 ms = increase(bucket{le="0.3"}[V]) / increase(count[V])  (exacto: 0.3 es bucket)
#   tasa 5xx    = increase(5xx[V]) / increase(total[V])   (/health y /metrics excluidos)
# =============================================================================
set -uo pipefail

NS="${NS:-proyecto-final}"
P_PROM="${P_PROM:-19021}"
INICIO="${1:-}"; FIN="${2:-}"; SALIDA="${3:-}"
[[ -n "$INICIO" && -n "$FIN" ]] || { sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
for cmd in kubectl curl python3; do command -v "$cmd" >/dev/null || { echo "Falta $cmd"; exit 1; }; done

TMP="$(mktemp -d)"
kubectl -n "$NS" port-forward deploy/prometheus "$P_PROM:9090" >"$TMP/pf.log" 2>&1 &
PF=$!
trap 'kill "$PF" 2>/dev/null; rm -rf "$TMP"' EXIT
for _ in $(seq 1 40); do curl -s -o /dev/null "http://localhost:$P_PROM/-/ready" && break; sleep 1; done

python3 - "http://localhost:$P_PROM" "$INICIO" "$FIN" "$SALIDA" <<'PY'
import json, sys, urllib.parse, urllib.request
from datetime import datetime
base, ini, fin, salida = sys.argv[1:5]
t0 = datetime.fromisoformat(ini.replace("Z", "+00:00")); t1 = datetime.fromisoformat(fin.replace("Z", "+00:00"))
seg = int((t1 - t0).total_seconds())
if seg < 60:
    sys.exit("La ventana debe ser de al menos 60 s")
V = f"{seg}s"
A = 'app="audits-api"'
NEG = 'handler=~"/auditorias|/auditorias/\\\\{id\\\\}"'
consultas = {
    "peticiones_totales": f"sum(increase(http_requests_total{{{A}}}[{V}]))",
    "peticiones_5xx": f'sum(increase(http_requests_total{{{A},status=~"5.."}}[{V}])) or vector(0)',
    "tasa_5xx": f'(sum(increase(http_requests_total{{{A},status=~"5.."}}[{V}])) or vector(0)) / sum(increase(http_requests_total{{{A}}}[{V}]))',
    "p95_negocio_s": f"histogram_quantile(0.95, sum by (le) (increase(http_request_duration_seconds_bucket{{{A},{NEG}}}[{V}])))",
    "p99_negocio_s": f"histogram_quantile(0.99, sum by (le) (increase(http_request_duration_seconds_bucket{{{A},{NEG}}}[{V}])))",
    "fraccion_le_300ms": f'sum(increase(http_request_duration_seconds_bucket{{{A},{NEG},le="0.3"}}[{V}])) / sum(increase(http_request_duration_seconds_count{{{A},{NEG}}}[{V}]))',
    "eventos_nuevos": f"sum(increase(auditorias_eventos_registrados_total{{{A}}}[{V}])) or vector(0)",
    "reintentos_idempotentes": f"sum(increase(auditorias_eventos_duplicados_total{{{A}}}[{V}])) or vector(0)",
    "errores_mongo": f"sum(increase(auditorias_mongo_errores_total{{{A}}}[{V}])) or vector(0)",
    "replicas_min": f"min_over_time((count(up{{{A}}} == 1))[{V}:15s])",
}
r = {}
for nombre, q in consultas.items():
    url = f"{base}/api/v1/query?" + urllib.parse.urlencode({"query": q, "time": fin})
    res = json.load(urllib.request.urlopen(url, timeout=30))["data"]["result"]
    r[nombre] = float(res[0]["value"][1]) if res else None
fmt = lambda v, f: "sin datos" if v is None or v != v else f(v)
p95, tasa = r["p95_negocio_s"], r["tasa_5xx"]
lineas = [
    f"# SLO lado servidor de audits-api: {ini} -> {fin} ({seg} s)", "",
    "| Indicador | Valor | Umbral | Cumple |", "|---|---|---|---|",
    f"| p95 negocio | {fmt(p95, lambda v: f'{v*1000:.1f} ms')} | < 300 ms | {fmt(p95, lambda v: 'sí' if v < 0.3 else 'NO')} |",
    f"| tasa 5xx | {fmt(tasa, lambda v: f'{v*100:.3f} %')} | < 1 % | {fmt(tasa, lambda v: 'sí' if v < 0.01 else 'NO')} |",
    "", "| Contexto | Valor |", "|---|---|",
]
for k in ("peticiones_totales", "peticiones_5xx", "p99_negocio_s", "fraccion_le_300ms", "eventos_nuevos",
          "reintentos_idempotentes", "errores_mongo", "replicas_min"):
    lineas.append(f"| {k} | {fmt(r[k], lambda v: f'{v:.4g}')} |")
lineas += ["", "Consultas exactas (evaluadas en time=fin):", "```"] + [f"{k}: {q}" for k, q in consultas.items()] + ["```"]
texto = "\n".join(lineas) + "\n"
print(texto)
if salida:
    open(salida, "w").write(texto)
PY

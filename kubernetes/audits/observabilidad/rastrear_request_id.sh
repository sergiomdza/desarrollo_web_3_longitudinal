#!/usr/bin/env bash
# =============================================================================
# Rastrea UNA petición entre dos servicios en Loki por su request_id
# (simulador emisor -> audits-api). Responsable: Juan Felipe, con Kevin.
#
# Uso (desde la raíz del repositorio):
#   bash kubernetes/audits/observabilidad/rastrear_request_id.sh            # genera una petición
#   bash kubernetes/audits/observabilidad/rastrear_request_id.sh <request_id> # busca una existente
#
# Sin argumento: hace POST /simulacion/operaciones (accion=solicitar, actor de prueba
# solicitante-sim-1) en simulador-prestamos con un X-Request-Id nuevo; el simulador llama por HTTP real a audits-service propagando el
# encabezado. Después consulta Loki con un selector que abarca AMBOS servicios
# (no se filtra solo app=audits-api) y guarda la traza ordenada por tiempo en
# backend/audits/evidencias/traza_request_id_<fecha UTC>/.
#
# Tipo de evidencia: SIMULADOR -> Auditorías (herramienta de prueba), no un backend real
# de otro equipo. Requiere simuladores desplegados y su colector de logs:
#   kubectl apply -f kubernetes/audits/observabilidad/alloy-simuladores.yaml
# =============================================================================
set -uo pipefail

NS="${NS:-proyecto-final}"
SIMULADOR="${SIMULADOR:-simulador-prestamos}"
OPERACION_DEFECTO='{"accion": "solicitar", "actor_id": "solicitante-sim-1"}'
OPERACION="${OPERACION:-$OPERACION_DEFECTO}"
REPO_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
P_SIM=18113 P_LOKI=13113
TMP="$(mktemp -d)"
PIDS=()
limpiar() { for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null || true; done; rm -rf "$TMP"; }
trap limpiar EXIT

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
tunel() {
  kubectl -n "$NS" port-forward "$1" "$2" >"$TMP/pf-${2%%:*}.log" 2>&1 &
  PIDS+=("$!")
  for _ in $(seq 1 40); do curl -s -o /dev/null "$3" && return 0; sleep 1; done
  cat "$TMP/pf-${2%%:*}.log"; echo "No se pudo abrir port-forward a $1"; exit 1
}

for cmd in kubectl curl python3; do command -v "$cmd" >/dev/null || { echo "Falta $cmd"; exit 1; }; done
SALIDA="$REPO_ROOT/backend/audits/evidencias/traza_request_id_$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$SALIDA"
INICIO="$(date -u -v-10M +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d '-10 min' +%Y-%m-%dT%H:%M:%SZ)"

tunel deploy/loki "$P_LOKI:3100" "http://localhost:$P_LOKI/ready"

RID="${1:-}"
if [[ -z "$RID" ]]; then
  RID="traza-$(date -u +%Y%m%dT%H%M%S)-$SIMULADOR"
  tunel "svc/$SIMULADOR" "$P_SIM:8080" "http://localhost:$P_SIM/health"
  INICIO="$(ts)"
  codigo="$(curl -sS -o "$SALIDA/respuesta_simulador.json" -w '%{http_code}' -X POST \
    -H "X-Request-Id: $RID" -H 'Content-Type: application/json' -d "$OPERACION" \
    "http://localhost:$P_SIM/simulacion/operaciones")"
  echo "POST /simulacion/operaciones en $SIMULADOR -> HTTP $codigo, request_id=$RID"
  echo "Esperando 20 s a que Alloy envíe los logs a Loki..."
  sleep 20
fi
FIN="$(ts)"
echo "$RID" > "$SALIDA/request_id.txt"

# Selector con los labels de AMBOS servicios; el filtro por request_id va en el contenido JSON.
CONSULTA="{namespace=\"$NS\", app=~\"audits-api|simulador-.+\"} |= \"$RID\" | json | request_id=\"$RID\""
echo "$CONSULTA" > "$SALIDA/consulta_logql.txt"
curl -sS -G "http://localhost:$P_LOKI/loki/api/v1/query_range" --data-urlencode "query=$CONSULTA" \
  --data-urlencode "start=$INICIO" --data-urlencode "end=$FIN" --data-urlencode "limit=500" \
  --data-urlencode "direction=forward" > "$SALIDA/loki_respuesta.json"

python3 - "$SALIDA" <<'PY'
import json, sys
d = sys.argv[1]
r = json.load(open(f"{d}/loki_respuesta.json"))
filas = []
for s in r.get("data", {}).get("result", []):
    app = s["stream"].get("app")
    for ns, linea in s["values"]:
        try:
            j = json.loads(linea)
        except ValueError:
            j = {"message": linea}
        filas.append((int(ns), app, s["stream"].get("pod"), j))
filas.sort(key=lambda f: f[0])
with open(f"{d}/traza.jsonl", "w") as f:
    for _, app, pod, j in filas:
        f.write(json.dumps({"app": app, "pod": pod, **j}, ensure_ascii=False) + "\n")
apps = sorted({f[1] for f in filas})
print(f"{len(filas)} líneas, servicios: {', '.join(apps) or 'ninguno'}")
for _, app, _, j in filas:
    extra = " ".join(f"{k}={j[k]}" for k in ("status_code", "modulo", "accion", "destino", "id_evento") if k in j)
    print(f"  {j.get('timestamp','?')}  {app:<20} {j.get('level','?'):<7} {j.get('message','')}  {extra}")
ok = len(apps) >= 2 and "audits-api" in apps
with open(f"{d}/resumen.md", "w") as f:
    f.write(f"# Traza por request_id (simulador -> Auditorías)\n\nResultado: **{'DOS SERVICIOS CON EL MISMO request_id' if ok else 'INCOMPLETO'}**\n\n"
            f"Servicios encontrados: {', '.join(apps) or 'ninguno'}. Líneas: {len(filas)}.\n\n"
            "Consulta LogQL usada: ver consulta_logql.txt (pegarla en Grafana > Explore > Loki para la captura).\n"
            "Tipo de evidencia: emisor SIMULADO, no backend real de otro equipo.\n")
if not ok:
    print("\nINCOMPLETO: si falta simulador-*, aplicar kubernetes/audits/observabilidad/alloy-simuladores.yaml;"
          " si falta audits-api, revisar el Alloy compartido (kubernetes/audits/levantar_logs_audits.sh).")
    sys.exit(1)
PY
echo "Evidencia en: ${SALIDA#"$REPO_ROOT"/}"

#!/usr/bin/env bash
# =============================================================================
# Genera, en pantalla, las evidencias del documento de entrega (sección 4 del
# Proyecto Final). Cada sección limpia la pantalla y espera unos segundos para
# poder tomar la captura.
#
# Uso (con el stack levantado por setup_app.sh):
#   bash backend/products/k8s/evidencias.sh
#   PAUSA=40 bash backend/products/k8s/evidencias.sh   # más tiempo por captura
#
#   1. Servicio y dependencias corriendo en Kubernetes (pods, HPA, probes, recursos)
#   2. Integración exitosa: crear un activo (Usuarios valida el token, Auditoría
#      registra el evento) con un X-Request-Id conocido
#   3. El evento quedó en Auditoría
#   4. Dependencia caída: Auditoría a 0 réplicas -> error controlado 503
#   5. Recuperación al volver Auditoría
#   6. Estructura de archivos del módulo
#   7. Deja abierto el port-forward de Grafana (Ctrl+C para terminar)
# =============================================================================
set -uo pipefail

NS=proyecto-final
PAUSA="${PAUSA:-30}"
RID="evidencia-rastreo-$(date +%H%M%S)"
EMAIL=evidencias@equipo2.mx
PASS=Evidencias-Equipo2
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PIDS=()
REPLICAS_AUDIT="$(kubectl -n $NS get deploy audits-api -o jsonpath='{.spec.replicas}')"

limpiar() {
  kubectl -n $NS scale deploy audits-api --replicas="$REPLICAS_AUDIT" >/dev/null 2>&1 || true
  for p in ${PIDS[@]+"${PIDS[@]}"}; do kill "$p" 2>/dev/null || true; done
}
trap limpiar EXIT

titulo() { clear; printf '\033[1;36m%s\033[0m\n\n' "$*"; }
pausa() { printf '\n\033[2m(captura... siguiente sección en %s s)\033[0m\n' "$PAUSA"; sleep "$PAUSA"; }

kubectl -n $NS port-forward svc/categorias-ubicaciones-service 18000:8000 >/dev/null 2>&1 & PIDS+=($!)
kubectl -n $NS port-forward svc/users-service 18001:8000 >/dev/null 2>&1 & PIDS+=($!)
kubectl -n $NS port-forward svc/audits-service 18004:8001 >/dev/null 2>&1 & PIDS+=($!)
sleep 4

# --- 1 ----------------------------------------------------------------------
titulo "1. Servicio y dependencias en Kubernetes (namespace $NS)"
kubectl -n $NS get pods -o wide | awk '{printf "%-46s %-6s %-9s %-9s %s\n",$1,$2,$3,$4,$7}'
echo
kubectl -n $NS get hpa
echo
echo "Deployment categorias-ubicaciones-api:"
kubectl -n $NS get deploy categorias-ubicaciones-api -o jsonpath='{range .spec.template.spec.containers[0]}  imagen:     {.image}
  requests:   cpu={.resources.requests.cpu} memoria={.resources.requests.memory}
  limits:     cpu={.resources.limits.cpu} memoria={.resources.limits.memory}
  readiness:  GET {.readinessProbe.httpGet.path}  cada {.readinessProbe.periodSeconds}s, timeout {.readinessProbe.timeoutSeconds}s, fallos {.readinessProbe.failureThreshold}
  liveness:   GET {.livenessProbe.httpGet.path}  cada {.livenessProbe.periodSeconds}s, timeout {.livenessProbe.timeoutSeconds}s, fallos {.livenessProbe.failureThreshold}
{end}'
echo "  estrategia: $(kubectl -n $NS get deploy categorias-ubicaciones-api -o jsonpath='{.spec.strategy.type} maxSurge={.spec.strategy.rollingUpdate.maxSurge} maxUnavailable={.spec.strategy.rollingUpdate.maxUnavailable}')"
echo
kubectl -n $NS top pods 2>/dev/null | grep -E "NAME|categorias|mongo|audits|backend"
pausa

# --- 2 ----------------------------------------------------------------------
curl -s -o /dev/null -X POST http://localhost:18001/usuarios/create -H 'Content-Type: application/json' \
  -d "{\"nombre\":\"Evidencias\",\"apellido\":\"Equipo2\",\"email\":\"$EMAIL\",\"role\":\"Admin\",\"password\":\"$PASS\"}"
TOKEN="$(curl -s -i -X POST http://localhost:18001/auth/token -d "username=$EMAIL&password=$PASS" | tr -d '\r' \
  | sed -n 's/^[Ss]et-[Cc]ookie: access_token="*[Bb]earer \([^";]*\).*/\1/p' | head -1)"
CUERPO='{"codigo":"EVID-'"$(date +%s)"'","nombre":"Proyector Epson (evidencia)","categoria":{"nombre":"Audiovisual"},"ubicacion":{"nombre":"Biblioteca","sede":"Mérida","piso":1},"valor_adquisicion":8900}'

titulo "2. Integración exitosa: Categorías -> Usuarios (token) y Auditoría (evento)"
echo "\$ curl -X POST /activos -H 'Authorization: Bearer <token de Usuarios>' -H 'X-Request-Id: $RID'"
echo
curl -s -i -X POST http://localhost:18000/activos -H "Authorization: Bearer $TOKEN" \
  -H "X-Request-Id: $RID" -H 'Content-Type: application/json' -d "$CUERPO" \
  | tr -d '\r' | grep -E '^HTTP|^x-request-id|^\{' | sed 's/,"/,\n  "/g'
echo
echo "Loki (Grafana -> Explore): {namespace=\"$NS\"} |= \"$RID\""
pausa

# --- 3 ----------------------------------------------------------------------
titulo "3. El evento quedó registrado en Auditoría (servicio del equipo 1)"
echo "\$ curl 'http://audits-service:8001/auditorias?modulo=productos'   (último evento)"
echo
curl -s "http://localhost:18004/auditorias?modulo=productos" | python3 -c '
import json,sys
d=json.load(sys.stdin); d=d if isinstance(d,list) else d.get("items", d.get("data", [d]))
print(json.dumps(d[-1] if d else d, ensure_ascii=False, indent=2))' 2>/dev/null \
  || curl -s "http://localhost:18004/auditorias" | head -c 1500
pausa

# --- 4 ----------------------------------------------------------------------
titulo "4. Dependencia caída: Auditoría escalada a 0 réplicas"
echo "\$ kubectl -n $NS scale deploy audits-api --replicas=0"
kubectl -n $NS scale deploy audits-api --replicas=0
kubectl -n $NS wait --for=delete pod -l app=audits-api --timeout=60s >/dev/null 2>&1 || sleep 10
kubectl -n $NS get deploy audits-api
echo
echo "\$ curl -X POST /activos ...   (Auditoría no responde)"
echo
curl -s -i -X POST http://localhost:18000/activos -H "Authorization: Bearer $TOKEN" \
  -H "X-Request-Id: $RID-caida" -H 'Content-Type: application/json' -d "${CUERPO/EVID-/EVIDC-}" \
  | tr -d '\r' | grep -E '^HTTP|^x-request-id|^\{' | sed 's/,"/,\n  "/g'
echo
echo "Log ERROR en Loki: {app=\"categorias-ubicaciones\"} | json | level=\"ERROR\" |= \"$RID-caida\""
echo "Lecturas siguen funcionando: GET /activos -> HTTP $(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" http://localhost:18000/activos)"
pausa

# --- 5 ----------------------------------------------------------------------
titulo "5. Recuperación: Auditoría de vuelta"
echo "\$ kubectl -n $NS scale deploy audits-api --replicas=$REPLICAS_AUDIT"
kubectl -n $NS scale deploy audits-api --replicas="$REPLICAS_AUDIT"
kubectl -n $NS rollout status deploy audits-api --timeout=180s
sleep 3
echo
curl -s -i -X POST http://localhost:18000/activos -H "Authorization: Bearer $TOKEN" \
  -H "X-Request-Id: $RID-recuperado" -H 'Content-Type: application/json' -d "${CUERPO/EVID-/EVIDR-}" \
  | tr -d '\r' | grep -E '^HTTP|^x-request-id'
pausa

# --- 6 ----------------------------------------------------------------------
titulo "6. Estructura de archivos de backend/products"
cd "$RAIZ/backend/products" && find . -maxdepth 2 \
  -not -path './.*' -not -path '*/__pycache__*' -not -path './carga/resultados*' -not -name '*.pyc' \
  | sort | sed -e 's#^\./##' -e '/^\.$/d' | awk -F/ '{ if (NF==1) print "├── " $1; else print "│   └── " $2 }' | column -c 160
pausa

# --- 7 ----------------------------------------------------------------------
titulo "7. Grafana abierto en http://localhost:3000  (deja esta ventana abierta; Ctrl+C para terminar)"
echo "request_id de esta corrida: $RID"
kubectl -n $NS port-forward svc/grafana-service 3000:3000

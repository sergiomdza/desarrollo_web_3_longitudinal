#!/usr/bin/env bash
# Funciones compartidas por demo_resiliencia.sh y demo_rollout.sh (no se corre sola).
#
# El cliente corre DENTRO del cluster (un pod con curl) y pega al Service
# categorias-ubicaciones-service, igual que Préstamos o Reportes. Un
# `kubectl port-forward` no sirve para esta prueba: se conecta a UN solo pod y
# se corta cuando ese pod se borra, aunque el servicio siga funcionando.
#
# El cliente: crea un usuario Admin y hace login en Usuarios, crea un activo de
# prueba y luego pide GET /activos/{id} cada 0.2 s durante DURACION segundos,
# imprimiendo "hora código". Al final borra el activo.

NS="${NS:-proyecto-final}"
IMAGEN_CLIENTE="curlimages/curl:8.11.1"

# iniciar_cliente <nombre-del-pod> <duracion-segundos>
iniciar_cliente() {
  local nombre="$1" duracion="$2"
  kubectl -n "$NS" delete pod "$nombre" --ignore-not-found --wait=true >/dev/null
  kubectl -n "$NS" run "$nombre" --image="$IMAGEN_CLIENTE" --restart=Never \
    --labels=app=cliente-demo --env="DURACION=$duracion" --command -- sh -c '
U=http://users-service:8000
A=http://categorias-ubicaciones-service:8000
EMAIL=demo.k8s@equipo2.test
PASS=DemoK8s-Equipo2
ALTA=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$U/usuarios/create" -H "Content-Type: application/json" \
  -d "{\"nombre\":\"Demo\",\"apellido\":\"K8s\",\"email\":\"$EMAIL\",\"role\":\"Admin\",\"password\":\"$PASS\"}")
# El token llega en la cookie access_token (Set-Cookie). Se toma del header y
# se manda en Authorization: la cookie es de users-service y curl no la
# mandaría a otro host.
LOGIN=$(curl -s -i -X POST "$U/auth/token" -d "username=$EMAIL&password=$PASS" | tr -d "\r")
TOKEN=$(printf "%s\n" "$LOGIN" | sed -n "s/^[Ss]et-[Cc]ookie: access_token=\"*[Bb]earer \([^\";]*\).*/\1/p" | head -1)
if [ -z "$TOKEN" ]; then
  echo "ERROR no se pudo iniciar sesión en Usuarios ($U). Alta del usuario: HTTP $ALTA. Login: $(printf "%s\n" "$LOGIN" | head -1) $(printf "%s\n" "$LOGIN" | tail -1)"
  exit 1
fi
AUTH="Authorization: Bearer $TOKEN"
R=$(curl -s -H "$AUTH" -X POST "$A/activos" -H "Content-Type: application/json" \
  -d "{\"codigo\":\"DEMO-$(date +%s)\",\"nombre\":\"Laptop de demostración\",\"categoria\":{\"nombre\":\"Tecnología\"},\"ubicacion\":{\"nombre\":\"Almacén\",\"sede\":\"Mérida\"},\"valor_adquisicion\":15000}")
ID=$(echo "$R" | sed -n "s/.*\"id\":\"\([0-9a-f]*\)\".*/\1/p")
[ -n "$ID" ] || { echo "ERROR no se pudo crear el activo: $R"; exit 1; }
echo "ACTIVO $ID"
FIN=$(( $(date +%s) + DURACION ))
while [ "$(date +%s)" -lt "$FIN" ]; do
  CODIGO=$(curl -s -o /dev/null -w "%{http_code}" -m 3 -H "$AUTH" "$A/activos/$ID")
  echo "$(date +%H:%M:%S) $CODIGO"
  sleep 0.2
done
echo "BORRADO $(curl -s -o /dev/null -w "%{http_code}" -H "$AUTH" -X DELETE "$A/activos/$ID")"
' >/dev/null
  # Espera a que el cliente haya creado su activo (o falle)
  for _ in $(seq 1 60); do
    if kubectl -n "$NS" logs "$nombre" 2>/dev/null | grep -q -e '^ACTIVO' -e '^ERROR'; then break; fi
    sleep 1
  done
  if kubectl -n "$NS" logs "$nombre" 2>/dev/null | grep -q '^ERROR'; then
    kubectl -n "$NS" logs "$nombre"
    echo "El cliente no pudo empezar (¿están arriba Usuarios y Auditoría?)"
    return 1
  fi
  echo "Cliente $nombre listo: $(kubectl -n "$NS" logs "$nombre" | grep '^ACTIVO')"
}

# esperar_cliente <nombre>: espera a que termine
esperar_cliente() {
  kubectl -n "$NS" wait --for=jsonpath='{.status.phase}'=Succeeded "pod/$1" --timeout=600s >/dev/null
}

# resumen_cliente <nombre>: cuenta respuestas por código; regresa 1 si hubo alguna distinta de 200
resumen_cliente() {
  local nombre="$1" log total errores
  log="$(kubectl -n "$NS" logs "$nombre")"
  total="$(printf '%s\n' "$log" | grep -cE '^[0-9]{2}:[0-9]{2}:[0-9]{2} ' || true)"
  errores="$(printf '%s\n' "$log" | grep -E '^[0-9]{2}:[0-9]{2}:[0-9]{2} ' | grep -vc ' 200$' || true)"
  echo "Requests: $total   Respuestas 200: $((total - errores))   Otras: $errores"
  printf '%s\n' "$log" | grep -E '^[0-9]{2}:[0-9]{2}:[0-9]{2} ' | awk '{print $2}' | sort | uniq -c | sed 's/^/   /'
  if [ "$errores" -gt 0 ]; then
    echo "Respuestas distintas de 200:"
    printf '%s\n' "$log" | grep -E '^[0-9]{2}:[0-9]{2}:[0-9]{2} ' | grep -v ' 200$' | sed 's/^/   /'
  fi
  printf '%s\n' "$log" | grep '^BORRADO' || true
  [ "$errores" -eq 0 ]
}

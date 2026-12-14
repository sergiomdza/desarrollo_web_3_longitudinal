# Runbook de Auditorías (audits-api)

Responsable: Juan Felipe. Para cualquiera de los cinco integrantes, durante el incidente de 10
minutos o en operación normal. Namespace `proyecto-final`. Guía de métricas y consultas:
[observabilidad.md](observabilidad.md).

## 0. Primeros 2 minutos (siempre igual)

```bash
kubectl -n proyecto-final port-forward deploy/grafana 3000:3000      # Grafana: http://localhost:3000/d/audits-api
kubectl -n proyecto-final get pods -o wide                            # ¿quién no está Running/Ready?
kubectl -n proyecto-final get events --sort-by=.lastTimestamp | tail -20
```

1. Dashboard `audits-api`, rango **últimos 15 min**: fila **SLO** (¿p95 o 5xx en rojo?) y
   **Operación** (réplicas con métricas, errores de MongoDB, respuestas por código).
2. Grafana → *Alerting → Alert rules*, carpeta "Auditorías (equipo 1)": ¿qué regla está en firing y desde cuándo?
3. Explore → Loki: `{app="audits-api"} | json | level=~"ERROR|CRITICAL"`. Abrir un registro y leer
   `message`, `tipo_error`, `destino`, `operacion`, `error.type`, `request_id`.
4. Formular **una** hipótesis con esos datos (no con el nombre del script que causó la falla),
   comprobarla con `kubectl`, proponer la acción y decir cómo se verifica.

Diferencia clave: **MongoDB** es la base de datos de Auditorías (dependencia de datos, mismo
namespace). Un **microservicio** (Usuarios, Productos, Préstamos o sus simuladores) es quien
**llama** a Auditorías: si falla, Auditorías no se entera (no recibe tráfico); si Auditorías
falla, el emisor ve el error en **sus** logs.

| Síntoma principal | Ir a |
|---|---|
| 503 + `Error en la operación con MongoDB` | [1](#1-mongodb-no-disponible) |
| p95 alto sin 5xx | [2](#2-latencia-alta) |
| Réplicas < 2, reinicios, alerta "sin réplicas" | [3](#3-pod-caído-o-reiniciando) |
| `OOMKilled`, CPU al límite | [4](#4-oom-o-recurso-saturado) |
| Rechazos `no_autenticado` / `prohibido` | [5](#5-rechazos-401--403) |
| Rechazos `validacion` / `conflicto_id_evento` | [6](#6-errores-de-contrato-422--409) |
| Emisor reporta `auditorias_no_disponible` | [7](#7-un-emisor-no-puede-contactar-a-auditorías) |

---

## 1. MongoDB no disponible

- **Síntomas**: alerta `Auditorías SLO-2` en firing; tasa 5xx alta; respuestas 503; panel
  *Errores de MongoDB* con `ServerSelectionTimeoutError`/`AutoReconnect`; rechazos
  `persistencia_no_disponible`. Solo la primera petición tras la falla espera `MONGO_TIMEOUT_MS`
  (2 s); las siguientes reciben 503 **inmediato** durante `MONGO_CORTE_S` (5 s) y el panel muestra
  `tipo_error=CortocircuitoAbierto` (la API no se cuelga ni agota hilos; ver `app/disponibilidad.py`).
- **Primer panel**: SLO-2 · Tasa 5xx vs umbral, y *Errores de MongoDB por operación y tipo*.
- **Loki**:
  ```logql
  {app="audits-api"} | json | message="Error en la operación con MongoDB" | line_format "{{.timestamp}} {{.operacion}} {{.tipo_error}} destino={{.destino}}"
  ```
- **Hipótesis**: el pod `audits-mongo-0` no existe/no está Ready, el Service no tiene endpoints o la URI/credenciales cambiaron.
- **Comprobar**:
  ```bash
  kubectl -n proyecto-final get statefulset audits-mongo; kubectl -n proyecto-final get pods -l app=audits-mongo
  kubectl -n proyecto-final get endpoints audits-mongo
  kubectl -n proyecto-final describe pod audits-mongo-0 | tail -20; kubectl -n proyecto-final logs audits-mongo-0 --tail=30
  ```
  `/health` de la API sigue en 200 (no revisa Mongo, a propósito: reiniciar la API no arregla la base).
- **Recuperar**: si está escalado a 0 → `kubectl -n proyecto-final scale statefulset/audits-mongo --replicas=1`
  y `kubectl -n proyecto-final rollout status statefulset/audits-mongo`. Si el pod falla al arrancar,
  leer sus logs (disco lleno, credenciales). **No** reiniciar la API como primera acción.
- **Verificar**: errores de MongoDB en 0, tasa 5xx < 1 %, la alerta vuelve a Normal (~2 min), un
  `GET /auditorias` con token responde 200.
- **Riesgo para datos**: los eventos de ese intervalo **no** se guardaron (503). Los emisores deben
  reintentar con el mismo `id_evento` (se deduplican: panel *Reintentos idempotentes*). **Nunca** borrar
  el PVC `datos-audits-mongo-0` ni el namespace `proyecto-final` (borraría el PVC): ahí están los datos.

## 2. Latencia alta

- **Síntomas**: SLO-1 p95 > 300 ms o % ≤ 300 ms < 95 %, sin 5xx (o pocos).
- **Primer panel**: SLO-1 · p95/p99 de negocio; luego *Latencia p50/p95/p99 por ruta* (¿todas las rutas o solo una?).
- **Loki** (peticiones lentas):
  ```logql
  {app="audits-api"} | json | message="Petición HTTP atendida" | duracion_ms > 300 | line_format "{{.method}} {{.ruta}} {{.status_code}} {{.duracion_ms}} ms pod={{.pod}}"
  ```
- **Hipótesis**: (a) CPU del pod al límite (throttling), (b) Mongo lento (consultas sin índice,
  colección grande, pool saturado → `WaitQueueTimeoutError`), (c) más carga que la medida.
- **Comprobar**:
  ```bash
  kubectl -n proyecto-final top pods -l app=audits-api      # CPU cerca del limit = throttling
  kubectl -n proyecto-final top pod audits-mongo-0
  kubectl -n proyecto-final get hpa                          # ¿ya está en el máximo?
  ```
  Si solo una ruta es lenta (p. ej. `GET /auditorias` con `offset` grande), es la consulta.
- **Recuperar**: (a) escalar réplicas o revisar `limits` (Juan Ake); (b) revisar índices
  (`python -m app.schema`, Eliam) y paginación; (c) reducir la carga de prueba.
- **Verificar**: p95 vuelve bajo 300 ms en 5 min de rate.
- **Riesgo**: ninguno para datos; si escala a timeouts del emisor habrá reintentos (duplicados 200, no pérdida).

## 3. Pod caído o reiniciando

- **Síntomas**: *Réplicas que exponen métricas* < 2; alerta `ninguna réplica expone métricas` si es 0;
  huecos en las series; posible pico breve de errores de transporte en el emisor.
- **Primer panel**: Réplicas que exponen métricas.
- **Loki**:
  ```logql
  {app="audits-api"} | json | message=~"Servicio de auditorías (iniciado|detenido)|Excepción no controlada.*"
  ```
  (cada arranque deja "Servicio de auditorías iniciado"; un error de configuración deja CRITICAL con traceback).
- **Hipótesis**: pod eliminado, probe fallando, imagen inexistente (`ImagePullBackOff`), configuración faltante (`CrashLoopBackOff`).
- **Comprobar**:
  ```bash
  kubectl -n proyecto-final get deploy audits-api; kubectl -n proyecto-final get pods -l app=audits-api
  kubectl -n proyecto-final describe pod <pod> | sed -n '/Events/,$p'
  kubectl -n proyecto-final logs <pod> --previous --tail=50
  ```
- **Recuperar**: un pod eliminado lo recrea el Deployment solo (esperar `rollout status`). Si está
  escalado a 0: `kubectl -n proyecto-final scale deploy/audits-api --replicas=2`. Imagen mala:
  `kubectl -n proyecto-final rollout undo deploy/audits-api`. Configuración: corregir ConfigMap/Secret y `rollout restart`.
- **Verificar**: 2 réplicas Ready, *Réplicas que exponen métricas* = 2, alerta en Normal.
- **Riesgo**: ninguno para datos (la API no guarda estado; los datos están en Mongo).

## 4. OOM o recurso saturado

- **Síntomas**: reinicios con `OOMKilled`, latencia creciente con CPU plana en el límite, HPA en el máximo.
- **Primer panel**: Réplicas que exponen métricas + SLO-1; Requests en curso (cola creciente).
- **Loki**: no hay log del OOM (el kernel mata el proceso); buscar el arranque siguiente con la consulta del escenario 3.
- **Comprobar**:
  ```bash
  kubectl -n proyecto-final get pods -l app=audits-api -o custom-columns=NOMBRE:.metadata.name,REINICIOS:.status.containerStatuses[0].restartCount,ULTIMO:.status.containerStatuses[0].lastState.terminated.reason
  kubectl -n proyecto-final top pods
  kubectl -n proyecto-final get deploy audits-api -o jsonpath='{.spec.template.spec.containers[0].resources}'
  ```
- **Recuperar**: subir el `limit` de memoria según lo medido o escalar réplicas (decisión de
  Juan Ake, con los números del reporte de carga); reducir carga mientras tanto.
- **Verificar**: sin reinicios nuevos en 10 min; memoria estable bajo el límite.
- **Riesgo**: peticiones en vuelo al morir el pod reciben error de transporte; los emisores reintentan.

## 5. Rechazos 401 / 403

- **Síntomas**: rechazos `no_autenticado` o `prohibido` (panel *Rechazos por motivo*); 401/403 en respuestas; eventos nuevos caen a 0 para un módulo.
- **Loki**:
  ```logql
  {app="audits-api"} | json | message=~"Token rechazado|Evento rechazado.*|Autenticación no configurada.*" | line_format "{{.message}} motivo={{.motivo}} causa={{.causa}} modulo={{.modulo}}"
  ```
- **Hipótesis**: token expirado (`token_expirado`), emisor/audiencia distintos, clave pública
  cambiada, emisor registrando a nombre de otro actor/módulo (`actor_distinto`, `modulo_no_autorizado`).
  Si son **503** `autenticacion_no_disponible`: falta la configuración `AUDITS_JWT_*` (falla cerrada).
- **Comprobar**: `kubectl -n proyecto-final get configmap audits-auth-config -o yaml` (emisor/audiencia;
  no imprimir Secrets), `kubectl -n proyecto-final logs deploy/audits-api | grep "Verificación JWT"`.
- **Recuperar**: renovar tokens del emisor (`simuladores.tokens`, solo pruebas), corregir el
  ConfigMap y `rollout restart`. **Nunca** desactivar la verificación para "que pase".
- **Verificar**: rechazos de ese motivo en 0, eventos nuevos del módulo de vuelta.
- **Riesgo**: los eventos rechazados no se guardaron; el emisor debe conservarlos y reenviarlos.

## 6. Errores de contrato (422 / 409)

- **Síntomas**: rechazos `validacion` (422) o `conflicto_id_evento` (409).
- **Loki**:
  ```logql
  {app="audits-api"} | json | message=~"Validación fallida|Conflicto de evento.*"
  ```
  `errores[].campo` y `errores[].motivo` dicen qué campo no cumple (los valores no se registran).
- **Hipótesis**: un emisor cambió su formato (campo extra, `fecha` sin zona horaria, acción no
  válida para el módulo) o reutiliza `id_evento` con datos distintos (bug del emisor).
- **Comprobar**: comparar con `contrato/openapi.yaml` (versión 2.0.0) y `docs/integracion.md`;
  `poetry run python -m contrato.sincronizar --url http://localhost:8001` si se sospecha que la API cambió.
- **Recuperar**: el **emisor** corrige su cuerpo; Auditorías no relaja la validación. Un 409 no se reintenta.
- **Verificar**: rechazos `validacion`/`conflicto_id_evento` en 0.
- **Riesgo**: eventos no registrados hasta que el emisor los corrija.

## 7. Un emisor no puede contactar a Auditorías

Aquí la falla la ve **el otro servicio**; en el dashboard de Auditorías solo se nota que **baja
el tráfico** (eventos nuevos/s de ese módulo caen) o no hay réplicas.

- **Síntomas**: el emisor (simulador) responde 503/504/502 `auditorias_no_disponible`; en Auditorías,
  *Réplicas que exponen métricas* en 0 o tráfico en 0.
- **Loki** (lado emisor):
  ```logql
  {app=~"simulador-.+"} | json | level="ERROR" | line_format "{{.service}} {{.message}} destino={{.destino}} causa={{.causa}}"
  ```
  (requiere `kubernetes/audits/observabilidad/alloy-simuladores.yaml` aplicado).
  `causa` distingue conexión rechazada (sin endpoints) de timeout (pods vivos pero lentos/colgados).
- **Hipótesis**: Deployment `audits-api` en 0 réplicas, Service sin endpoints, DNS/URL mal
  configurada en el emisor (`simuladores-config`), o pods no Ready.
- **Comprobar**:
  ```bash
  kubectl -n proyecto-final get deploy audits-api; kubectl -n proyecto-final get endpoints audits-service
  kubectl -n proyecto-final get configmap simuladores-config -o jsonpath='{.data.AUDITORIAS_URL}'
  ```
- **Recuperar**: escalar `audits-api` a 2 o corregir la URL del emisor; luego reenviar pendientes
  (`POST /simulacion/pendientes/reintentar` en los simuladores; en emisores reales, su outbox).
- **Verificar**: errores del emisor en 0, eventos nuevos/s del módulo de vuelta, pendientes en 0.
- **Riesgo**: los pendientes de los simuladores viven en memoria; si el simulador se reinicia se pierden
  (limitación documentada de la herramienta de prueba, no de Auditorías).

---

## Qué NO hacer

- Borrar PVC, volúmenes o la base para "limpiar" (pérdida de bitácora; no es solución general).
- Reiniciar todo sin hipótesis: borra la evidencia (`--previous`) y no explica la causa.
- Desactivar autenticación, validación o la alerta para quitar el síntoma.
- Imprimir Secrets o tokens en la terminal compartida o en capturas.

Comprobación de este runbook: el escenario "MongoDB caído" se recorrió en Kind el 13-dic
([evidencia](../evidencias/emiliano_2026-12-13/mongo_caido_despues_alerta/resumen.md)); de ahí salió el
cortocircuito de `app/disponibilidad.py`. Los demás escenarios se recorren en el ensayo de
[ensayo_incidente.md](ensayo_incidente.md); anotar aquí lo que haya que corregir.

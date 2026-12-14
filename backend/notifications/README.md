# Equipo 6 — Notificaciones

Microservicio del sistema de gestión de activos institucionales que guarda y
envía los avisos ligados a los préstamos: recordatorios de devolución, alertas
de vencimiento, confirmaciones de aprobación o rechazo y mensajes generales.
Reacciona a los eventos del módulo de Préstamos y consulta a Usuarios los datos
de contacto de cada destinatario.

**Integrantes:** Victor Becerra · Andres Saldana · Maria Alejandra Kantun · Gabriel Kuuk

| Contenido de la carpeta | Qué es |
| --- | --- |
| `app/` | Código FastAPI (`main.py` endpoints, `usuarios.py` cliente de Usuarios, `observability.py` logs y métricas, `eventos.py` reglas de Préstamos) |
| `tests/` | Pruebas unitarias con pytest (Mongo y Usuarios simulados) |
| `k8s/` | Manifiestos de Kubernetes, dashboard y alerta de Grafana, scripts para levantar todo |
| `contrato/openapi.yaml` | Contrato OpenAPI de lo que expone el servicio |
| `carga/` | Prueba de carga k6, scripts para correrla, resultados y `REPORTE.md` |

## Entidades

**Notificacion** (colección `notificaciones` en MongoDB, base `notifications_db`):

| Campo | Descripción |
| --- | --- |
| `codigo` | Identificador funcional único (índice único) |
| `tipo` | `recordatorio_devolucion`, `alerta_vencimiento`, `confirmacion_aprobacion`, `confirmacion_rechazo`, `notificacion_general` |
| `canal` | `email`, `whatsapp`, `push`, `in_app` |
| `destinatario_id` | ID del usuario en el módulo de Usuarios |
| `contacto` | `{nombre, email}` obtenidos de Usuarios al crear o cambiar el destinatario |
| `contacto_pendiente` | `true` si se guardó sin contacto porque Usuarios no respondió (modo degradado) |
| `prestamo_id`, `titulo`, `mensaje` | Datos del aviso |
| `estado` | `pendiente`, `enviada`, `leida`, `fallida`, `cancelada` |
| `fecha_programada`, `leida_at`, `created_at`, `updated_at` | Fechas |

**EventoPrestamo** (lo que envía Préstamos): `evento`, `prestamo_id`, `usuario_id`,
`activo_nombre`, `fecha_devolucion`, `motivo`, `canal`.

## Endpoints

| Método | Ruta | Descripción |
| --- | --- | --- |
| GET | `/health` | Estado de la API y MongoDB (lo usan las probes) |
| GET | `/metrics` | Métricas en formato Prometheus |
| POST | `/notificaciones` | Crear notificación; consulta el contacto en Usuarios |
| GET | `/notificaciones` | Listar con filtros `tipo`, `estado`, `destinatario_id`, `prestamo_id`, `skip`, `limit` |
| GET | `/notificaciones/{id}` | Obtener por ID |
| PUT | `/notificaciones/{id}` | Actualizar (si cambia el destinatario, vuelve a consultar Usuarios) |
| PATCH | `/notificaciones/{id}/leida` | Marcar como leída |
| DELETE | `/notificaciones/{id}` | Eliminar |
| POST | `/notificaciones/despachar` | Marca como `enviada` las `pendiente` cuya `fecha_programada` ya pasó |
| POST | `/eventos/prestamos` | Recibe un evento de Préstamos y genera las notificaciones |

Contrato completo: [`contrato/openapi.yaml`](contrato/openapi.yaml). Se genera desde el
código con `poetry run python scripts/exportar_contrato.py` y la prueba
`tests/test_contrato.py` falla si deja de coincidir con lo que la API expone.

## Integraciones

| Dirección | Servicio | Llamada | Para qué |
| --- | --- | --- | --- |
| Saliente | Usuarios & Autenticación (Equipo 5) | `GET users-service:8000/usuarios/{id}` | Nombre y email del destinatario |
| Entrante | Préstamos / Solicitudes (Equipo 4) | `POST notificaciones/eventos/prestamos` | Avisar al aprobar, rechazar, vencer o devolver |

Reglas de la llamada a Usuarios (`app/usuarios.py`):

- **Dirección por configuración:** `USERS_SERVICE_URL` en el ConfigMap, con el
  nombre del Service de Kubernetes (`http://users-service.proyecto-final.svc.cluster.local:8000`).
- **Timeout explícito:** `USERS_TIMEOUT_SECONDS` = 1.5 s por intento.
- **Reintentos con espera creciente:** hasta `USERS_MAX_RETRIES` = 2 (esperas de 0.2 s y
  0.4 s), solo porque es un GET (seguro de repetir) y solo ante fallas
  transitorias (no se pudo conectar, o Usuarios respondió 502/503/504). Un
  timeout no se reintenta: alargaría la espera del cliente.
- **X-Request-Id:** se toma del request entrante (o se genera), se registra en
  cada log como `request_id`, se devuelve en la respuesta y se envía a Usuarios,
  que lo registra como `id_peticion`.
- **Errores controlados:** nunca un 500 genérico.

| Qué pasa con Usuarios | Respuesta de Notificaciones |
| --- | --- |
| Responde 200 | 201/200 normal, con `contacto` |
| Responde 404 | **422** `El destinatario '...' no existe en Usuarios.` |
| No se puede conectar (caído, 0 réplicas) | **503** tras 3 intentos |
| Tarda más de 1.5 s | **504** |
| Responde 5xx o un cuerpo inválido | **502** |

Cuerpo de los 502/503/504:

```json
{
  "detail": "El servicio de Usuarios no está disponible.",
  "dependencia": "usuarios",
  "causa": "No se pudo conectar con Usuarios (ConnectError: ...).",
  "request_id": "k6-carga-12-40-1734..."
}
```

En cada falla queda un log `ERROR` "Fallo la llamada a dependencia" con
`destino`, `resultado`, `causa`, `intentos` y `request_id` (sin credenciales).

**Degradación controlada en `/eventos/prestamos`:** si Usuarios falla, el evento
de Préstamos no se pierde: las notificaciones se guardan con
`contacto_pendiente: true`, la respuesta es 200 y queda constancia en el log
(`WARNING` "Evento procesado en modo degradado") y en la métrica
`notificaciones_sin_contacto_total`.

## Levantar todo desde cero (Kind)

Requisitos: Docker Desktop corriendo, `kind`, `kubectl` y `git` en el PATH.

```powershell
# Windows (PowerShell), desde la raíz del repo
powershell -ExecutionPolicy Bypass -File backend\notifications\k8s\levantar_notificaciones.ps1
#   -Construir  -> construye la imagen con el código local en vez de jalarla de GHCR
```

```bash
# macOS / Linux
bash backend/notifications/k8s/levantar_notificaciones.sh
#   CONSTRUIR=1 ...  (recomendado en Mac con Apple Silicon: la imagen publicada es amd64)
```

El script, en orden:

1. Crea el cluster Kind `web3` (1 control-plane + 2 workers) y el namespace `proyecto-final` si no existen.
2. Instala **metrics-server** con `--kubelet-insecure-tls` (lo necesita el HPA en Kind).
3. Aplica los manifiestos compartidos de `kubernetes/`: MongoDB (StatefulSet), Prometheus, Grafana, Loki y Alloy.
4. Levanta la dependencia **Usuarios** con el manifiesto del Equipo 5 (`kubernetes/users/backend_deployment.yaml`). Si su imagen no se puede jalar, la construye desde `backend/users`.
5. Levanta **Notificaciones**: ConfigMap, Secret, Services, Deployment (imagen por SHA), HPA y PDB.
6. Importa el dashboard `Notificaciones - Equipo 6` y crea la alerta del SLO en Grafana.
7. Abre los port-forwards (Windows) y guarda la salida en `k8s/ultima_ejecucion.log`.

| Qué | URL |
| --- | --- |
| Swagger de Notificaciones | http://localhost:8005/docs |
| Swagger de Usuarios | http://localhost:8001/docs |
| Prometheus (targets) | http://localhost:9090/targets |
| Grafana | http://localhost:3000/d/notificaciones (`grafana_admin` / `web3`) |

### Manifiestos (`k8s/`)

| Archivo | Contenido |
| --- | --- |
| `configmap.yaml` | Mongo (host, puerto, BD), `SERVICE_NAME` y la configuración de Usuarios (URL, timeout, reintentos) |
| `secret.yaml` | Usuario y contraseña de MongoDB |
| `deployment.yaml` | 2 réplicas, imagen fijada por SHA, probes, `requests`/`limits`, `preStop` y rolling update sin pérdida |
| `service.yaml` | Service `notificaciones:80` y Service headless `notificaciones-metrics` (Prometheus lee cada réplica) |
| `hpa.yaml` | HPA por CPU: mínimo 2, máximo 5, objetivo 70 % |
| `pdb.yaml` | Siempre queda al menos 1 réplica durante mantenimientos |
| `grafana/` | Dashboard y regla de alerta |

**Probes:** readiness cada 5 s (timeout 2 s, 3 fallas) y liveness cada 10 s
(inicio a los 15 s, timeout 3 s, 3 fallas), ambas a `/health`, que solo
revisa MongoDB. No revisa Usuarios a propósito: si Usuarios cae, reiniciar
nuestros pods no arregla nada y solo agregaría caídas.

**Recursos:** ver la justificación con datos de la prueba de carga en
[`carga/REPORTE.md`](carga/REPORTE.md#requests-y-limits).

**Rollout sin errores:** `maxUnavailable: 0` + `maxSurge: 1`, readiness probe,
`preStop: sleep 5` (da tiempo a que el pod salga de los endpoints antes de
apagarse) y `--timeout-graceful-shutdown 10` en Uvicorn.

## CI/CD

`.github/workflows/cicd_equipo_6_notifications.yaml` corre en cada push a
`equipo_6_final`, en este orden. Si un paso falla, los siguientes no corren y la
imagen no se publica:

1. Instalar dependencias con Poetry
2. Lint con `ruff check`
3. Pruebas con `pytest` y cobertura (`--cov-fail-under=70`)
4. Construir la imagen con etiqueta = SHA del commit
5. Escaneo con Trivy (`severity: CRITICAL`, `ignore-unfixed: true`, `exit-code: 1`)
6. Prueba de humo: Kind efímero, despliegue de Mongo + Notificaciones y `curl /health`
7. Publicar `ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-notifications:<sha>`
8. Escribir ese SHA en `k8s/deployment.yaml` (commit automático con `[skip ci]`), para que el Deployment nunca use `latest`

## Pruebas unitarias

```bash
cd backend/notifications
poetry install
poetry run ruff check .
poetry run pytest --cov=app --cov-report=term-missing
```

MongoDB se sustituye por `mongomock-motor` y Usuarios por `respx`, así que no
se necesita nada corriendo. Cubren el CRUD, 404, 422, 409, 400, la caída de
Usuarios (503 con log ERROR), el timeout (504), respuestas inválidas (502), el
reintento que se recupera, la degradación de eventos, la propagación de
`X-Request-Id`, las métricas y el contrato OpenAPI.

## Observabilidad

Métricas en `/metrics` (todas con labels de valores acotados, nunca IDs):

| Métrica | Tipo | Labels |
| --- | --- | --- |
| `http_requests_total` | Counter | `method`, `handler`, `status_code` |
| `http_request_duration_seconds` | Histogram | `method`, `handler` |
| `http_response_size_bytes` | Histogram | `method`, `handler` |
| `http_requests_in_progress` | Gauge | `method` |
| `notificaciones_creadas_total` | Counter | `tipo`, `canal`, `origen` (manual / evento) |
| `notificaciones_estado_total` | Counter | `estado` (enviada, leida, cancelada...) |
| `eventos_prestamo_total` | Counter | `evento` |
| `notificaciones_sin_contacto_total` | Counter | — |
| `dependencia_requests_total` | Counter | `destino`, `resultado` (ok, no_encontrado, timeout, error_conexion, error_http, respuesta_invalida) |
| `dependencia_latencia_seconds` | Histogram | `destino` |
| `dependencia_reintentos_total` | Counter | `destino` |

Dashboard **Notificaciones - Equipo 6** (todo filtrado por `app="notifications-backend"`):
SLOs (p95 y tasa de 5xx contra su objetivo), tráfico HTTP, negocio,
dependencias, CPU/memoria por réplica y logs de error de Loki.

Alerta **Notificaciones - SLO errores 5xx > 1 %**: se dispara si la tasa de 5xx
pasa de 1 % durante 2 minutos.

Logs: JSON, una línea por evento, con `timestamp`, `level`, `service`, `pod`,
`message`, `request_id`, `method`, `path` y el contexto del evento.

**Rastrear una petición a través de Notificaciones y Usuarios** (Grafana → Explore → Loki):

```logql
{app=~"notifications-backend|users-backend"} |= "<request_id>"
```

Notificaciones guarda el ID en `request_id` y Usuarios en `id_peticion`; el
filtro por texto encuentra ambos. El `request_id` sale en el encabezado
`X-Request-Id` de cada respuesta.

## Pruebas de carga y SLOs

SLOs definidos antes de correr las pruebas:

| SLO | Objetivo | Por qué |
| --- | --- | --- |
| Latencia | p95 < 300 ms con 30 usuarios virtuales | Una notificación se crea dentro de un flujo de Préstamos; 300 ms deja margen para que la cadena completa (Préstamos → Notificaciones → Usuarios) se sienta inmediata |
| Errores | 5xx < 1 % | Cualquier 5xx es una falla nuestra o de una dependencia; 404/422 provocados no cuentan |

```powershell
powershell -ExecutionPolicy Bypass -File backend\notifications\carga\correr_carga.ps1              # SLOs con 30 VUs
powershell -ExecutionPolicy Bypass -File backend\notifications\carga\correr_carga.ps1 -Modo estres  # ¿dónde se rompe?
powershell -ExecutionPolicy Bypass -File backend\notifications\carga\correr_carga.ps1 -Modo caida -UsuariosCaido
```

```bash
bash backend/notifications/carga/correr_carga.sh
MODO=estres bash backend/notifications/carga/correr_carga.sh
MODO=caida USUARIOS_CAIDO=1 bash backend/notifications/carga/correr_carga.sh
```

k6 corre como Job dentro del cluster (sin port-forward de por medio). La mezcla
es 70 % lecturas / 30 % escrituras sobre 7 endpoints con datos variados, con
calentamiento, rampa y carga sostenida. Cada corrida guarda en
`carga/resultados/<modo>-<fecha>/` la salida de k6, el CPU/memoria de los pods,
el estado del HPA y las especificaciones de la máquina.

Resultados en la laptop del equipo (i5-11400H, Docker con 12 CPUs y 7.4 GiB):

| | Resultado |
| --- | --- |
| SLOs con 30 VUs | Cumplidos: p95 = 10.6 ms y 0.007 % de 5xx (antes de optimizar: 239 ms y 0.02 %) |
| Dónde se rompe | Latencia entre 200 VUs (p95 130 ms) y 300 VUs (p95 389 ms), ≈ 370–515 req/s; errores nunca |
| Qué se satura primero | MongoDB (~4 CPUs con 400 VUs); Notificaciones quedó a la mitad de su límite |
| Cuello de botella corregido | Índices compuestos para el listado + caché de 60 s del contacto de Usuarios |
| Usuarios caído | Creaciones con 503/504 controlados, eventos en modo degradado, alerta disparada, recuperación sola en ~1.5 min |

Detalle completo y evidencia: [`carga/REPORTE.md`](carga/REPORTE.md).

## Runbook

Primero abre el dashboard **Notificaciones - Equipo 6** (últimos 15 min) y mira
la fila de SLOs. Después sigue el caso que coincida.

### Usuarios caído o lento

- **Síntomas:** sube la tasa de 5xx; en "Requests por status_code" aparecen 503
  (caído) o 504 (lento); se dispara la alerta del SLO.
- **Revisar primero:** panel **Llamadas a Usuarios por resultado** (`error_conexion` = caído,
  `timeout` = lento) y **Latencia de llamadas a Usuarios**.
- **Loki:** `{app="notifications-backend"} | json | message="Fallo la llamada a dependencia"`
  (la `causa` dice si fue conexión o timeout).
- **Confirmar:** `kubectl -n proyecto-final get deploy backend` y `kubectl -n proyecto-final get pods -l app=users-backend`.
- **Acción:** levantar Usuarios (`kubectl -n proyecto-final scale deploy backend --replicas=2`) o
  revisar sus logs (`{app="users-backend"}`). Mientras tanto los eventos de Préstamos siguen
  entrando en modo degradado (`contacto_pendiente: true`).

### MongoDB no disponible

- **Síntomas:** los pods de Notificaciones salen de Ready (la readiness llama a `/health`);
  "Réplicas scrapeadas (UP)" baja; las peticiones fallan con 500 o el Service queda sin endpoints.
- **Revisar primero:** `kubectl -n proyecto-final get pods` (¿`mongo-0` Running?) y los eventos del pod.
- **Loki:** `{app="notifications-backend"} | json | level="ERROR"` (errores de pymongo:
  `ServerSelectionTimeoutError`).
- **Acción:** `kubectl -n proyecto-final rollout restart statefulset/mongo`; si es el PVC o el
  nodo, `kubectl -n proyecto-final describe pod mongo-0`. Los datos persisten en el PVC.

### Latencia alta

- **Síntomas:** el p95 del SLO pasa de 300 ms.
- **Revisar primero:** **Latencia p95 por ruta** (¿una ruta o todas?), **CPU por réplica**
  (¿cerca de 0.5 cores = límite?) y **Latencia de llamadas a Usuarios** (¿la lentitud viene de Usuarios?).
- **Confirmar:** `kubectl -n proyecto-final get hpa notificaciones` y `kubectl -n proyecto-final top pods`.
- **Loki:** `{app="notifications-backend"} | json | duration_ms > 300` para ver qué peticiones tardan.
- **Acción:** si es CPU, el HPA debe estar subiendo réplicas (si está en el máximo, subir
  `maxReplicas`); si es Usuarios, escalar Usuarios; si es una ruta de listado, revisar
  índices de Mongo.

### Pods reiniciándose

- **Revisar:** `kubectl -n proyecto-final get pods` (columna RESTARTS) y
  `kubectl -n proyecto-final describe pod <pod>` (¿`OOMKilled`? → subir `limits.memory`;
  ¿liveness fallida? → revisar Mongo).

## Desarrollo local sin Kubernetes

```bash
cd backend/notifications
docker compose up --build -d   # MongoDB + Usuarios + API
```

- API: http://localhost:8000/docs · Usuarios: http://localhost:8001/docs
- Colección de Postman: `postman/notificaciones.postman_collection.json`

## Contrato con Préstamos

```json
{
  "evento": "prestamo_aprobado",
  "prestamo_id": "PREST-100",
  "usuario_id": "6750aa000000000000000001",
  "activo_nombre": "Proyector Epson",
  "fecha_devolucion": "2026-10-08T12:00:00Z",
  "motivo": null,
  "canal": "in_app"
}
```

| `evento` | Notificaciones que se generan |
| --- | --- |
| `prestamo_aprobado` | `confirmacion_aprobacion` (enviada) + `recordatorio_devolucion` programado 1 día antes de `fecha_devolucion` |
| `prestamo_rechazado` | `confirmacion_rechazo` con el `motivo` |
| `prestamo_por_vencer` | `alerta_vencimiento` |
| `prestamo_vencido` | `alerta_vencimiento` y cancela el recordatorio pendiente |
| `prestamo_devuelto` | `notificacion_general` y cancela recordatorios y alertas pendientes |

El evento es idempotente: el `codigo` de cada notificación es
`<PREFIJO>-<prestamo_id>`, así que si Préstamos reintenta no se duplica nada.

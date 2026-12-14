# Módulo de Auditorías

## Descripción

API FastAPI + MongoDB para registrar acciones de Usuarios, Productos y Préstamos.
Cada evento conserva módulo, acción, actor, recurso, fecha y detalles. Las
consultas permiten filtrar por módulo, actor y acción con paginación.

La creación admite reintentos sin duplicados mediante un índice único de MongoDB.
Los registros del CRUD anterior se conservan en su colección y se atienden con
rutas de compatibilidad; no se inventa un módulo para sus datos históricos.

- [API, esquema, seguridad y pruebas](docs/api_mongodb.md).
- [Entrega e interfaces para los siguientes integrantes](docs/entrega_api_mongodb.md).
- [Observabilidad: métricas de negocio, dashboard, SLO, alertas y Loki](docs/observabilidad.md).
- [Runbook por falla probable](docs/runbook.md) · [Ensayo de incidente y preguntas de defensa](docs/ensayo_incidente.md).
- [Estado de la entrega: matriz requisito → responsable → evidencia](docs/estado_entrega.md).

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/` | Estado del proceso |
| GET | `/health` | Salud del proceso; no comprueba MongoDB |
| GET | `/metrics` | Instrumentación Prometheus existente |
| POST | `/auditorias` | Evento nuevo (`201`) o reintento idéntico (`200`) |
| GET | `/auditorias` | Lista paginada con filtros `modulo`, `actor_id`, `accion` |
| GET | `/auditorias/{id}` | Consulta de un evento por UUID |
| GET / POST | `/legacy/auditorias` | Lista/creación del formato histórico |
| GET / PUT / DELETE | `/legacy/auditorias/{id}` | CRUD histórico por ID entero |

Documentación interactiva: `/docs`; definición real de la API: `/openapi.json`.
Los eventos nuevos no se editan ni borran. Los clientes del CRUD anterior deben
usar el prefijo `/legacy/auditorias`; los detalles de compatibilidad están en la guía.

Las operaciones requieren un JWT en `Authorization: Bearer`, verificado localmente
(firma, emisor, audiencia, expiración). `AUDITORIAS:POST` para registrar y
`AUDITORIAS:GET` para consultar; el actor del evento debe ser el `sub` del token.
Sin configuración `AUDITS_JWT_*` la API falla cerrada (`503`). Todas las respuestas
llevan `X-Request-Id`. Contrato versionado en `contrato/openapi.yaml`. Detalles,
guía para emisores, simuladores y pendientes: [docs/integracion.md](docs/integracion.md).

## Kubernetes y rendimiento — Juan Ake

La fuente única de despliegue final es `k8s/`: dos réplicas, Mongo persistente,
Secrets generados fuera de Git, probes, recursos, HPA y selección de imagen por SHA.
Procedimiento reproducible: [despliegue](docs/despliegue.md).
Resultados y límites efectivamente medidos: [reporte de rendimiento](docs/reporte_rendimiento.md).
Las instrucciones históricas del parcial que siguen no sustituyen este procedimiento final.

## Desarrollo local y pruebas

Desde `backend/audits`:

```bash
poetry install --no-root
# Copiar .env.example a .env y configurar conexión/DB/colección del entorno.
poetry run python -m app.schema
poetry run uvicorn app.main:app --host 0.0.0.0 --port 8001
```

Esquema e índices se preparan sin insertar o reemplazar datos. El hostname Mongo
debe ser accesible desde el proceso; el DNS del Service se usa dentro de Kubernetes.

```bash
poetry run pytest -m 'not integration' --cov=app --cov-report=term-missing --cov-fail-under=70
# Toda la suite, con MongoDB temporal aislado y limpieza automática:
bash scripts/probar_api_mongo.sh
```

## Integraciones

Auditoría **no llama** a otros microservicios (tabla de dependencias del proyecto: *Consume:
Ninguno*); su única dependencia es MongoDB. **La llaman** Usuarios, Préstamos y
Categorías/Productos con `POST /auditorias`. Mientras los backends reales de esos equipos
no emiten eventos, el equipo usa tres simuladores (pods separados que hacen HTTP real al
Service `audits-service`, con timeout, reintentos y `X-Request-Id`): ver
[docs/integracion.md](docs/integracion.md).

| Quién llama | Operación | Cómo |
|---|---|---|
| Usuarios & Autenticación | alta, baja, cambio de rol | `POST /auditorias` con `modulo=usuarios` |
| Préstamos / Solicitudes | solicitar, aprobar, devolver | `POST /auditorias` con `modulo=prestamos` |
| Categorías & Ubicaciones (productos) | crear, modificar, eliminar | `POST /auditorias` con `modulo=productos` |
| Reportes / auditores | consulta | `GET /auditorias?modulo=&actor_id=&accion=` y `GET /auditorias/{id}` |
| Auditoría → MongoDB | persistencia | `MONGO_URI` (Secret) con DNS del Service, `MONGO_TIMEOUT_MS` (ConfigMap) |

Si MongoDB no responde, la API devuelve **503** con cuerpo JSON y registra un log `ERROR`
con la causa y el destino; nunca un 500 genérico.

## Levantar todo desde cero (Kind, API, Mongo, simuladores y observabilidad)

Procedimiento verificado de punta a punta el 13-dic-2026 en un cluster nuevo
(`audits-emiliano`). Requisitos: Docker, Kind, kubectl y Python 3. Desde la raíz del repo:

```bash
# 1. Cluster aislado (no cambia tu contexto habitual de kubectl)
export AUDITS_STATE_DIR="${TMPDIR:-/tmp}/audits-local"
KIND_CLUSTER_NAME=audits-local bash backend/audits/k8s/crear_kind.sh
export KUBECONFIG="$AUDITS_STATE_DIR/kubeconfig" KUBE_CONTEXT=kind-audits-local

# 2. API + MongoDB (StatefulSet con PVC). Imagen publicada por el pipeline, por SHA:
SHA=<sha de 40 caracteres publicado en GHCR>
bash backend/audits/k8s/desplegar.sh --context "$KUBE_CONTEXT" --sha "$SHA"
kubectl --context "$KUBE_CONTEXT" -n proyecto-final apply -f backend/audits/k8s/hpa.yaml

# 3. Dependencias del módulo: emisores simulados de Usuarios, Productos y Préstamos
#    (genera claves y tokens de PRUEBA fuera de Git, en $AUDITS_STATE_DIR/secretos)
REF=ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits:$SHA
bash backend/audits/k8s/demo.sh "$KUBE_CONTEXT" "$REF"

# 4. Stack de observabilidad (Prometheus, Grafana, Loki, Alloy) y metrics-server (HPA)
bash backend/audits/k8s/observabilidad.sh "$KUBE_CONTEXT"
bash backend/audits/k8s/metrics_server.sh "$KUBE_CONTEXT"

# 5. Acceso (cada uno en su terminal) e importación del dashboard y las alertas
kubectl --context "$KUBE_CONTEXT" -n proyecto-final port-forward svc/audits-service 18005:8001
kubectl --context "$KUBE_CONTEXT" -n proyecto-final port-forward svc/grafana-service 15000:3000
python3 backend/audits/k8s/importar_dashboard.py --context "$KUBE_CONTEXT"
GRAFANA_PORT=15001 PROM_PORT=15091 bash kubernetes/audits/importar_dashboard_audits.sh
```

- API: <http://localhost:18005/health> y <http://localhost:18005/docs>.
- Grafana: <http://localhost:15000/d/audits-api> (dashboard) y `/alerting/list` (alertas).
- Comprobación: `kubectl --context "$KUBE_CONTEXT" -n proyecto-final get pods,hpa`.
- Para probar una imagen construida en local sin publicarla, agregar `--candidata-local`
  a `desplegar.sh` después de `docker build -t "$REF" backend/audits`.

Detalle de probes, recursos, HPA, rollout y persistencia: [docs/despliegue.md](docs/despliegue.md).
Los YAML antiguos del parcial (`kubernetes/audits/backend_deployment.yaml`, `crear_auditorias.sh`)
ya no son el procedimiento de la entrega final.

### Ver los logs

```bash
kubectl --context "$KUBE_CONTEXT" -n proyecto-final logs -l app=audits-api --tail=50
```

En Grafana → Explore → Loki: `{app="audits-api"} | json`.

---

## CI/CD

Workflow exclusivo: `.github/workflows/cicd_equipo_1_audits.yaml`. Corre en cada push a
`equipo_1_final` que toque Auditorías, en este orden bloqueante: Poetry → lint → pytest con
cobertura ≥ 70 % → build linux/amd64 + linux/arm64 → Trivy (CRITICAL corregibles) → humo en
Kind efímero → publicación en GHCR del mismo artefacto aprobado.

La imagen se identifica solo con el SHA completo del commit:

```text
ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits:<sha de 40 caracteres>
```

No se publican `latest` ni etiquetas de rama. Para desplegar un SHA publicado:

```bash
bash backend/audits/ci/render.sh --sha <sha> | kubectl apply -f -
```

Detalle, matriz de pruebas, Trivy, humo, evidencias y checklist: [docs/calidad_cicd.md](docs/calidad_cicd.md).

## Pruebas de carga y SLO

### SLO

Los SLO están versionados en [`carga/slo/slos-v1.json`](carga/slo/slos-v1.json). Emiliano Martinez, Juan Ake y Juan Felipe Cervantes los acordaron el 13-dic-2026, **antes** de la medición formal.

| SLO | Objetivo | Medición (k6) | Por qué este valor |
|---|---|---|---|
| **SLO-1** Latencia | **p95 < 300 ms** en los endpoints de negocio (`POST /auditorias`, `GET /auditorias`, `GET /auditorias/{id}`) | `http_req_duration{fase:sostenida, clase:negocio}` | Los emisores registran la auditoría al confirmar cada operación. 300 ms deja margen dentro de sus timeouts de 2–3 s con reintentos. |
| **SLO-2** Errores | **5xx < 1 %** de las respuestas | `tasa_5xx{fase:sostenida}` = 5xx / respuestas recibidas | Un 5xx obliga al emisor a reintentar. El 1 % es el presupuesto de error de la ventana. |

**Condiciones de la medición:**
- Carga de 40 rps: 1 min de calentamiento, 2 min de rampa y **10 min sostenidos**.
- Mezcla: 60 % escrituras (20 % por cada uno de Usuarios, Productos y Préstamos) y 40 % lecturas. Las lecturas son 60 % filtradas, 30 % individuales y 10 % paginadas.
- Base con al menos 20 000 documentos.
- k6 corre dentro del clúster, para no medir el port-forward.

**Validez de la corrida** (no son SLO): `errores_fixture == 0`, `errores_negocio == 0` y errores de transporte < 1 %.

En Grafana, el dashboard `audits-api` muestra los dos SLO en su primera fila. La alerta «Auditorías SLO-2: tasa 5xx > 1 %» se dispara cuando la tasa 5xx supera el 1 % durante 2 minutos.

### Ejecutar k6

Requiere el clúster del apartado "Levantar todo desde cero". `demo.sh` genera las credenciales de prueba en `$AUDITS_STATE_DIR/secretos/`, fuera de Git. Desde la raíz del repo:

```bash
export KUBECONFIG="$AUDITS_STATE_DIR/kubeconfig" KUBE_CONTEXT=kind-audits-local
export CREDENCIALES_FILE="$AUDITS_STATE_DIR/secretos/credenciales.json"

MODO=cluster PERFIL=humo bash backend/audits/carga/run_k6.sh                          # validar credenciales (~30 s)
MODO=cluster PERFIL=semilla SEMILLA_TOTAL=20000 bash backend/audits/carga/run_k6.sh   # crear >= 20 000 documentos
MODO=cluster PERFIL=base bash backend/audits/carga/run_k6.sh                           # medición formal de los SLO
MODO=cluster PERFIL=estres TASA_INICIAL=50 PASO=50 TASA_MAXIMA=600 \
  RAMPA_ESCALON=15s ESCALON=45s VUS_MAX=800 bash backend/audits/carga/run_k6.sh        # punto de ruptura
```

Cada corrida deja su resultado en `carga/resultados/<fecha>-<perfil>/`. El archivo `resumen.md` indica si se cumplen los umbrales. El script sale con código 0 si se cumplen y 99 si no.

Para medir con la dependencia caída, deja corriendo `MODO=cluster PERFIL=continuo DURACION=11m TASA_CONTINUA=20 bash backend/audits/carga/run_k6.sh` y en otra terminal ejecuta `MONGO_STS=audits-mongo bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --confirmar`.

Los perfiles, las variables y los escenarios de falla están en [carga/README.md](carga/README.md).

### Resultados (13/14-dic-2026, Kind en Apple M5)

| Corrida | Resultado |
|---|---|
| Formal, 40 rps (`PERFIL=base`) | **Cumple.** p95 de negocio 13.75 ms, 5xx 0 %, transporte 0 %, 27 160 peticiones. |
| Estrés por escalones de 50 a 600 rps | Cumple hasta **300 rps**. A **350 rps** deja de cumplir (p95 962 ms, 2.17 % de 5xx). |
| Qué se satura primero | **MongoDB** (una sola instancia) llegó a 983m de su límite de 1 CPU. La API llegó a 432m de 500m. |
| MongoDB caído durante la carga | Errores de transporte: 54.28 % sin el cortocircuito y 0.011 % con él (`app/disponibilidad.py`). |

Análisis completo, hardware y evidencias: [docs/reporte_rendimiento.md](docs/reporte_rendimiento.md) y [`evidencias/emiliano_2026-12-13/k6/`](evidencias/emiliano_2026-12-13/k6/).

---

## Estructura del módulo

```text
backend/audits/
├── app/
│   ├── dependencies.py
│   ├── models.py
│   ├── repository.py
│   ├── schema.py
│   ├── routers/
│   │   ├── auditorias.py
│   │   └── legacy.py
│   ├── database.py
│   ├── main.py
│   ├── observabilidad.py     # métricas de negocio y contexto de errores
│   └── logging_config.py
├── docs/
│   ├── api_mongodb.md
│   ├── calidad_cicd.md
│   ├── entrega_api_mongodb.md
│   ├── observabilidad.md
│   ├── runbook.md
│   ├── ensayo_incidente.md
│   └── estado_entrega.md
├── tests/
├── contrato/           # openapi.yaml generado desde la app + sincronizar.py
├── simuladores/        # 3 emisores SIMULADOS, emisor de tokens de prueba, escenarios, k8s
├── evidencias/         # resultados de ejecuciones reales (sin secretos)
├── ci/                 # render por SHA, humo Kind, trazabilidad del artefacto
├── carga/              # k6, SLO versionado, runner
├── scripts/probar_api_mongo.sh
├── .env.example
├── crear_auditorias.sh
├── Dockerfile
├── poetry.lock
├── pyproject.toml
└── README.md
```

El despliegue final (`k8s/`) lo integra su responsable; su ausencia no se presenta
como trabajo terminado.

---

Cambiar el entorno de default a proyecto-final

Ejecutar el comando
```bash
kubectl apply -f monitoring_tools.yaml -n proyecto-final
```
---

## Métricas (Prometheus + Grafana)

La instrumentación está en `app/main.py` (librería `prometheus-fastapi-instrumentator`) y se expone en `/metrics`. Las rutas se registran con su plantilla (`/auditorias` y `/auditorias/{id}`) y se excluyen `/health` y `/metrics`.

| Métrica | Tipo | Labels | Panel |
|---|---|---|---|
| `http_requests_total` | Counter | handler, method, status | Total de requests / Requests por status code |
| `http_request_duration_seconds` | Histogram (s) | handler, method | Latencia p50/p95/p99 |
| `http_requests_inprogress` | Gauge | handler, method | Requests en curso |
| `http_response_size_bytes` | Histogram (bytes) | handler, method | Tamaño de las respuestas |

El histograma de latencia incluye el bucket 0.3 s (umbral del SLO-1).

Métricas de negocio (proyecto final, `app/observabilidad.py`; labels de catálogo cerrado, nunca IDs ni actor):

| Métrica | Tipo | Labels | Qué cuenta |
|---|---|---|---|
| `auditorias_eventos_registrados_total` | Counter | modulo, accion | eventos nuevos confirmados en MongoDB (201) |
| `auditorias_eventos_duplicados_total` | Counter | modulo | reintentos idempotentes (200) |
| `auditorias_eventos_rechazados_total` | Counter | motivo | `POST /auditorias` no registrado (422, 401, 403, 409, 503…) |
| `auditorias_mongo_errores_total` | Counter | operacion, tipo_error | fallas de MongoDB atendidas por la API |

Auditorías no hace llamadas salientes: está exento de las métricas de dependencias (detalle en
[docs/observabilidad.md](docs/observabilidad.md#5-dependencias-exención-de-métricas-salientes)).

Prometheus agrega el label `app="audits-api"` al job `auditorias`, y el dashboard (`kubernetes/audits/grafana/audits-dashboard.json`, uid `audits-api`) filtra por ese label (constante, no editable). Secciones: SLO (p95 de negocio y tasa 5xx), negocio, operación/dependencias, logs Loki y los paneles HTTP del Proyecto 2.

Importar dashboard y reglas de alerta en el Grafana compartido (idempotente):

```bash
bash kubernetes/audits/importar_dashboard_audits.sh
```

Herramientas de diagnóstico y evidencia (detalle en la guía):

```bash
kubectl apply -f kubernetes/audits/observabilidad/alloy-simuladores.yaml          # logs de simuladores (entorno aislado)
bash kubernetes/audits/observabilidad/rastrear_request_id.sh                      # misma petición en 2 servicios (Loki)
bash kubernetes/audits/observabilidad/consultar_slo.sh <inicio UTC> <fin UTC>     # SLO de una ventana fija
bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --confirmar            # EXTRA alerta: Mongo caído y recuperación
```

---

## Formato de logs (JSON)

El logger se configura en `app/logging_config.py` y se aplica al inicio de `app/main.py` (antes de importar la base de datos). No usa librerías extra: es `logging` de la librería estándar con un `JsonFormatter` propio.

- Cada evento sale en **stdout** como **un objeto JSON por línea**, que Alloy recoge y envía a Loki.
- Campos fijos: `timestamp` (UTC, ISO 8601), `level`, `service`, `logger` y `message`.
- Campos de contexto: lo que se pase en `extra` se agrega al JSON.
- Excepciones: el tipo, el mensaje y el traceback van en el campo `error` **del mismo registro**, no en líneas sueltas. También las excepciones no controladas al arrancar (p. ej. si falta `MONGO_URI`).
- Uvicorn: se quitan sus handlers de texto plano para que sus mensajes (arranque, apagado, errores) salgan con el mismo formato JSON. El **access log** (`uvicorn.access`, una línea por request, incluidas `/health` y `/metrics`) queda desactivado.
- Datos sensibles: si un mensaje llegara a incluir una URI `mongodb://usuario:contraseña@...`, las credenciales se reemplazan por `***:***`.
- `SERVICE_NAME` y `LOG_LEVEL` se leen del ConfigMap `audits-config`.

Uso desde el código:

```python
from app.logging_config import get_logger

logger = get_logger("app")
logger.info("Auditoría creada", extra={"auditoria_id": 5})
```

```json
{"timestamp": "2026-11-15T23:41:09.027Z", "level": "INFO", "service": "audits-api", "logger": "app", "message": "Auditoría creada", "auditoria_id": 5}
```

En Grafana (Explore -> Loki): `{app="audits-api"} | json`

---

## Runbook (resumen)

Detalle de cada escenario (síntomas, consulta, comprobación, acción, verificación y riesgos): [docs/runbook.md](docs/runbook.md).

| Falla | Primer panel (dashboard `audits-api`) | Consulta Loki | Acción |
|---|---|---|---|
| MongoDB no disponible | SLO-2 tasa 5xx; Errores de MongoDB | `{app="audits-api"} \| json \| message="Error en la operación con MongoDB"` | revisar `statefulset/audits-mongo` y endpoints; escalar a 1; nunca borrar el PVC |
| Latencia alta | SLO-1 p95/p99; latencia por ruta | `{app="audits-api"} \| json \| message="Petición HTTP atendida" \| duracion_ms > 300` | `kubectl top`; réplicas/limits; índices de Mongo |
| Pod caído o reiniciando | Réplicas que exponen métricas | `{app="audits-api"} \| json \| message=~"Servicio de auditorías.*"` | `describe`/`logs --previous`; escalar o `rollout undo` |
| OOM / recurso saturado | Réplicas; requests en curso | (arranque posterior al OOM) | `kubectl top`; ajustar limits con lo medido |
| Rechazos 401/403 | Rechazos por motivo | `{app="audits-api"} \| json \| message="Token rechazado"` | revisar emisor/audiencia/clave; renovar token de prueba |
| Errores de contrato 422/409 | Rechazos por motivo | `{app="audits-api"} \| json \| message="Validación fallida"` | el emisor corrige su cuerpo según `contrato/openapi.yaml` |
| Un emisor no contacta a Auditorías | Réplicas; eventos nuevos por módulo | `{app=~"simulador-.+"} \| json \| level="ERROR"` | escalar `audits-api`, revisar Service/URL del emisor; reenviar pendientes |

## Integrantes del equipo

**Equipo 1**

- Eliam Matus Salvador
- Kevin Emanuel Garabita Córdova
- Juan Felipe Cervantes Alonzo
- Emiliano Martinez Ramon
- Juan Ramon Ake Canul
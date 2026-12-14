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

Los manifiestos, pipeline y dashboard siguientes describen la infraestructura
previa. Sus cambios para la entrega final corresponden a las otras partes del
equipo; todavía no prueban cumplimiento de SHA, carga, HPA o SLOs.

---

## Levantar el proyecto desde cero

### 1. Crear el namespace

```bash
kubectl create namespace proyecto-final
```

Si el namespace ya existe, este paso puede omitirse.

### 2. Levantar MongoDB

Desde la raíz del repositorio:

```bash
kubectl apply -f kubernetes/mongo_statefulset.yaml
```

Verificar que MongoDB esté corriendo:

```bash
kubectl get pods -n proyecto-final
```

Debe aparecer el pod:

```text
mongo-0
```

con estado `Running`.

### 3. Preparar la inicialización

Entrar a la carpeta del módulo:

```bash
cd backend/audits
```

El script actualizado prepara el esquema sin insertar registros. En Kubernetes
necesita que la API con la nueva imagen esté desplegada: ejecutarlo al terminar
el paso 4. La alternativa local está descrita arriba.

Regresar a la raíz del repositorio:

```bash
cd ../..
```

### 4. Desplegar la API

La imagen Docker de la API es generada y publicada automáticamente en GitHub Container Registry mediante GitHub Actions.

Aplicar el manifiesto:

```bash
kubectl apply -f kubernetes/audits/backend_deployment.yaml
```

Verificar los pods:

```bash
kubectl get pods -n proyecto-final
```

Deben aparecer dos réplicas de `audits-api` y el pod de MongoDB con estado `Running`:

```text
audits-api-xxxxxxxxxx-xxxxx    Running
audits-api-xxxxxxxxxx-xxxxx    Running
mongo-0                        Running
```

También se pueden verificar el Deployment y Service:

```bash
kubectl get deployments -n proyecto-final
kubectl get services -n proyecto-final
```

Después de que la API esté disponible, preparar el esquema:

```bash
bash backend/audits/crear_auditorias.sh
```

No usar el antiguo script de semillas que reemplazaba documentos por ID.

### 5. Probar la API

Realizar un port-forward del servicio:

```bash
kubectl port-forward -n proyecto-final svc/audits-service 8001:8001
```

Mientras el comando permanezca ejecutándose, la API estará disponible en:

```text
http://localhost:8001
```

Comprobar el estado:

```text
http://localhost:8001/health
```

Documentación Swagger:

```text
http://localhost:8001/docs
```

Desde `/docs` se pueden consultar los modelos y probar las rutas con una
identidad validada cuando el adaptador de autenticación esté integrado.

### 6. Ver los logs

Para obtener los pods de la API:

```bash
kubectl get pods -n proyecto-final -l app=audits-api
```

Para consultar los logs:

```bash
kubectl logs -n proyecto-final <nombre-del-pod>
```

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
Pruebas de carga y SLO: [carga/README.md](carga/README.md).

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
| MongoDB no disponible | SLO-2 tasa 5xx; Errores de MongoDB | `{app="audits-api"} \| json \| message="Error en la operación con MongoDB"` | revisar `statefulset/mongo` y endpoints; escalar a 1; nunca borrar el PVC |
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
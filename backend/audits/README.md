# Módulo de Auditorías

## Descripción

API FastAPI + MongoDB para **crear auditorías** de acciones confirmadas en
Productos y Préstamos, según el diagrama de Auditoría y Cumplimiento.

Guarda módulo, acción, usuario validado, fecha, recurso afectado y sus detalles.
Valida la sesión mediante Usuarios y admite reintentos sin duplicar eventos.
Se implementa la creación y la consulta por usuario; los demás filtros quedan pendientes. El CRUD
de ejemplo anterior se reemplaza por el contrato de eventos; los documentos
históricos se conservan en MongoDB.

## Integración con Productos y Préstamos

Consultar **[README_INTEGRACION.md](README_INTEGRACION.md)** para el contrato,
los seis eventos admitidos, ejemplos, autenticación, reintentos, preparación de
MongoDB y responsabilidades de los equipos emisores.

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/` | Comprueba que la API está funcionando |
| GET | `/health` | Comprueba el estado del servicio |
| GET | `/metrics` | Expone las métricas para Prometheus |
| POST | `/auditorias` | Crea una auditoría (`201`) o reconoce un reintento (`200`) |
| GET | `/auditorias/usuario/{usuario_id}` | Auditorías realizadas por un usuario |

Documentación interactiva: `/docs`. No se exponen endpoints de actualización ni
eliminación de auditorías.

### Consulta por usuario

```text
GET /auditorias/usuario/{usuario_id}?limit=50&skip=0
Authorization: Bearer <token>
```

- Requiere una sesión válida de un usuario activo (igual que el POST). En esta
  entrega no se restringe la consulta por permisos del módulo.
- Devuelve las auditorías del usuario, de la más reciente a la más antigua
  (por `fecha`), con paginación: `limit` de 1 a 100 (por defecto 50) y `skip`.
- Los documentos históricos del CRUD anterior no se incluyen.

```json
{"usuario": "id-del-usuario", "total": 3, "limit": 50, "skip": 0, "auditorias": [ ... ]}
```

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
kubectl apply -f kubernetes/audits/mongo_statefulset.yaml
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

### 3. Crear la colección de auditorías

Entrar a la carpeta del módulo:

```bash
cd backend/audits
```

Ejecutar el script:

```bash
bash crear_auditorias.sh
```

El script crea o actualiza el validador de `auditorias` en `DB_Proyecto` y conserva
los documentos históricos. No inserta ni reemplaza registros. Ejecutarlo antes
de enviar eventos con el nuevo contrato.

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

Desde `/docs` se puede probar la creación con una sesión válida de Usuarios.
Para desarrollo local, configurar `USERS_VALIDATE_URL`; consultar el README de integración.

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

El workflow:

```text
.github/workflows/cicd_equipo_1_audits.yaml
```

se ejecuta automáticamente al realizar un push a la rama `equipo_1`.

El pipeline construye la imagen Docker del módulo y la publica en GitHub Container Registry:

```text
ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits
```

Las imágenes utilizan los tags (`<rama>` en minúsculas, con `/` convertido a `-`):

```text
<rama>-<run>
<rama>-latest
```

El Deployment utiliza `main-latest` con:

```yaml
imagePullPolicy: Always
```

por lo que Kubernetes obtiene la imagen publicada en GHCR.

Cuando se publique una nueva versión, se puede reiniciar el Deployment con:

```bash
kubectl rollout restart deployment/audits-api -n proyecto-final
```

---

## Estructura del módulo

```text
backend/audits/
├── app/
│   ├── __init__.py
│   ├── auth.py
│   ├── logging_config.py
│   ├── database.py
│   ├── main.py
│   └── models.py
├── .dockerignore
├── .gitignore
├── crear_auditorias.sh
├── Dockerfile
├── poetry.lock
├── pyproject.toml
├── README_INTEGRACION.md
├── tests/test_creacion.py
└── README.md

kubernetes/audits/
├── backend_deployment.yaml
└── mongo_statefulset.yaml

.github/workflows/
└── cicd_equipo_1_audits.yaml
```

---

Cambiar el entorno de default a proyecto-final

Ejecutar el comando
```bash
kubectl apply -f monitoring_tools.yaml -n proyecto-final
```
---

## Métricas (Prometheus + Grafana)

La instrumentación está en `app/main.py` (librería `prometheus-fastapi-instrumentator`) y se expone en `/metrics`. Las rutas se registran con su plantilla (`/auditorias`) y se excluyen `/health` y `/metrics`.

| Métrica | Tipo | Labels | Panel |
|---|---|---|---|
| `http_requests_total` | Counter | handler, method, status | Total de requests / Requests por status code |
| `http_request_duration_seconds` | Histogram (s) | handler, method | Latencia p50/p95/p99 |
| `http_requests_inprogress` | Gauge | handler, method | Requests en curso |
| `http_response_size_bytes` | Histogram (bytes) | handler, method | Tamaño de las respuestas |

Prometheus agrega el label `app="audits-api"` al job `auditorias`, y el dashboard (`kubernetes/audits/grafana/audits-dashboard.json`, uid `audits-api`) filtra por ese label.

Para levantar todo en Kind e importar el dashboard:

```bash
bash kubernetes/audits/levantar_metricas_audits.sh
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

## Integrantes del equipo

**Equipo 1**

- Eliam Matus Salvador
- Kevin Emanuel Garabita Córdova
- Juan Felipe Cervantes Alonzo
- Emiliano Martinez Ramon
- Juan Ramon Ake Canul
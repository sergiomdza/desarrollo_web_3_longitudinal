# Categorías & Ubicaciones (Equipo 2)

Microservicio del sistema de gestión de activos institucionales que mantiene el
**catálogo de activos** de la institución: qué activos existen, a qué categoría
pertenecen, en qué ubicación física se encuentran y en qué estado están.

Está construido con **FastAPI**, guarda sus datos en **MongoDB** y se despliega
en un cluster local de **Kubernetes (kind)** con una imagen publicada en GHCR
por **GitHub Actions**.

## Entidad principal: Activo

Cada activo lleva su categoría y su ubicación embebidas en el mismo documento.

| Campo               | Tipo      | Reglas                                                     |
| ------------------- | --------- | ---------------------------------------------------------- |
| `id`                | string    | Lo genera MongoDB (solo en respuestas)                     |
| `codigo`            | string    | Obligatorio, 1–50 caracteres (ej. `TEC-001`)               |
| `nombre`            | string    | Obligatorio, 1–120 caracteres                              |
| `categoria`         | objeto    | `nombre` (obligatorio) y `descripcion` (opcional)          |
| `ubicacion`         | objeto    | `nombre` y `sede` (obligatorios), `piso` (opcional, ≥ 0)   |
| `estado`            | enum      | `libre` (default) o `prestado`                             |
| `valor_adquisicion` | número    | Obligatorio, mayor a 0                                     |
| `descripcion`       | string    | Opcional, hasta 500 caracteres                             |

Los modelos Pydantic están en [`models.py`](models.py) y validan tanto las
entradas como las salidas del API.

Al arrancar, el servicio convierte los estados del Parcial 2 que sigan en
Mongo: `disponible`, `mantenimiento` y `baja` pasan a `libre`, y `en_uso` a
`prestado`. Si ya no hay estados viejos, no cambia nada.

### Colecciones en MongoDB

Usamos el MongoDB común del namespace `proyecto-final`; nuestros datos viven en
la base de datos `equipo_2`, separada de la de los demás equipos:

| Colección     | Contenido                                |
| ------------- | ---------------------------------------- |
| `activos`     | Los activos del catálogo (CRUD del API)  |
| `categorias`  | Catálogo de categorías                   |
| `ubicaciones` | Catálogo de ubicaciones físicas          |

Los nombres de la base y de las colecciones se leen de variables de entorno
(`MONGO_DB_NAME`, `ACTIVOS_COLLECTION`, `CATEGORIAS_COLLECTION`,
`UBICACIONES_COLLECTION`), igual que la cadena de conexión `MONGO_URI`. Nada
de esto está escrito en el código: en Kubernetes llega por el ConfigMap
`categorias-ubicaciones-config` y el Secret `categorias-ubicaciones-secret`.

## Endpoints

| Método   | Ruta                  | Descripción                                                                                   | Respuestas      |
| -------- | --------------------- | --------------------------------------------------------------------------------------------- | --------------- |
| `GET`    | `/`                   | Mensaje de bienvenida del servicio                                                            | 200             |
| `GET`    | `/health`             | Indica si el servicio está vivo y si MongoDB responde                                         | 200             |
| `POST`   | `/activos`            | Crea un activo                                                                                | 201, 422        |
| `GET`    | `/activos`            | Lista los activos. Filtros opcionales: `estado`, `categoria`, `ubicacion`, `codigo`, `nombre` | 200, 422        |
| `GET`    | `/activos/{id}`       | Obtiene un activo por su ID                                                                   | 200, 404        |
| `PUT`    | `/activos/{id}`       | Actualiza un activo                                                                           | 200, 404, 422   |
| `DELETE` | `/activos/{id}`       | Elimina un activo                                                                             | 204, 404        |
| `PATCH`  | `/activos/{id}/estado` | Cambia el estado a `libre` o `prestado` (lo usa Préstamos). Body: `{"estado": "prestado"}` | 200, 404, 409, 422 |

Los filtros de texto (`categoria`, `ubicacion`, `codigo`, `nombre`) no
distinguen mayúsculas y aceptan coincidencias parciales, por ejemplo
`GET /activos?categoria=tecno&estado=libre`.

Todos los de `/activos` además pueden responder 401, 403 o 503 (ver
[Autenticación y permisos](#autenticación-y-permisos)).

La documentación interactiva (Swagger) está en `/docs`.

El contrato con los equipos que consumen este módulo (Préstamos y Reportes) está en
[`contrato/openapi.yaml`](contrato/openapi.yaml) (ver [Contrato OpenAPI](#contrato-openapi)).

## Estructura de archivos

```text
backend/products/
├── main.py                  # App FastAPI y endpoints
├── models.py                # Modelos Pydantic
├── database.py              # Conexión a MongoDB (configuración por variables de entorno)
├── logging_config.py        # Logs en JSON (formatter + configuración de Uvicorn)
├── metrics.py               # Métricas de Prometheus y ruta /metrics
├── auth.py                  # Token + permisos de PRODUCTOS (dependencia usuario_actual)
├── usuarios_client.py       # Cliente HTTP hacia /auth/validate de Usuarios
├── scripts/seed_activos.py  # Crea las colecciones e inserta 10 activos
├── tests/                   # Pruebas con pytest
├── contrato/openapi.yaml    # Contrato OpenAPI para Préstamos y Reportes
├── carga/                   # Pruebas de carga con k6 (script, runners y reporte)
├── k8s/                     # Manifiestos de Kubernetes del módulo
│   ├── namespace.yaml           # Namespace compartido proyecto-final
│   ├── secret.yaml              # MONGO_URI hacia el Mongo común
│   ├── backend_configmap.yaml   # Base, colecciones, URLs de Usuarios y Auditoría
│   ├── backend_deployment.yaml  # Deployment del API (probes, recursos, rollout) + Service
│   ├── hpa.yaml                 # [Extra] Autoescalado por CPU (2 a 5 réplicas)
│   ├── pdb.yaml                 # PodDisruptionBudget (mínimo 1 disponible)
│   ├── kind-config.yaml         # Cluster: 1 control-plane + 2 workers
│   ├── setup_app.sh             # Levanta TODO desde cero en kind
│   ├── actualizar_imagen.sh     # Pone en el Deployment la imagen SHA publicada
│   ├── smoke_test.sh            # Prueba de humo (la usa el pipeline)
│   ├── demos/                   # demo_resiliencia.sh y demo_rollout.sh
│   └── observabilidad/          # Dashboard, alerta del SLO y Service de métricas
│       ├── metrics_service.yaml     # Service headless para raspar cada pod
│       ├── grafana_dashboard.json   # Dashboard del módulo
│       ├── grafana_alerta_slo.json  # Regla de alerta del SLO de errores 5xx
│       ├── crear_alerta_slo.sh      # Crea la alerta en Grafana por su API
│       └── prometheus_config.yaml, alloy_config.yaml, alloy_rbac.yaml,
│           setup_observabilidad.sh  # Alternativa para el stack de clase en `default`
├── pyproject.toml           # Dependencias (Poetry) y configuración de ruff/cobertura
├── poetry.lock
├── Dockerfile
├── .dockerignore
└── docker-compose.yaml      # Para correrlo en local sin Kubernetes

kubernetes/                  # Compartido con los demás equipos
├── mongo_statefulset.yaml   # MongoDB común (StatefulSet + PVC 1Gi + Service)
├── monitoring_tools.yaml    # Prometheus + Grafana
└── logging.yaml             # Loki + Alloy

.github/workflows/
└── categorias_ubicaciones_build_image.yaml  # CI/CD: lint, pruebas, Trivy, humo y push a GHCR
```

## Levantar todo desde cero

### Requisitos

- [Docker Desktop](https://www.docker.com/) abierto
- [kind](https://kind.sigs.k8s.io/), `kubectl`, `curl` y Python 3
- [Poetry](https://python-poetry.org/) >= 2.0 (para el script de datos y las pruebas)
- En Windows: correr los scripts desde **Git Bash**

### 1. Crear el cluster y desplegar todo

Desde la raíz del repositorio:

```bash
bash backend/products/k8s/setup_app.sh
```

El script ([`k8s/setup_app.sh`](k8s/setup_app.sh)) es idempotente (se puede
correr varias veces) y deja todo listo en el namespace `proyecto-final`:

1. Cluster kind `web3` con `kind-config.yaml` (1 control-plane + 2 workers), si
   no existe.
2. **metrics-server** (para `kubectl top` y el HPA), con `--kubelet-insecure-tls`
   porque los kubelets de kind usan certificados autofirmados.
3. **MongoDB** común (`kubernetes/mongo_statefulset.yaml`: StatefulSet + PVC 1Gi).
4. **Usuarios** (equipo 5) y **Auditoría** (equipo 1) con sus manifiestos de
   `kubernetes/users/` y `kubernetes/audits/` y las imágenes que publican en GHCR.
5. **Prometheus, Grafana, Loki y Alloy** (`kubernetes/monitoring_tools.yaml` y
   `kubernetes/logging.yaml`).
6. **Nuestro API**: Secret, ConfigMap, Deployment + Service, HPA, PDB y el
   Service headless de métricas.
7. Espera a que todo esté listo, importa el dashboard en Grafana y crea la
   alerta del SLO.

Usa la imagen que dice `k8s/backend_deployment.yaml`
(`ghcr.io/sergiomdza/categorias-ubicaciones:<sha7>`); para probar otra:
`IMAGE_TAG=<sha7> bash backend/products/k8s/setup_app.sh`.

Verifica:

```bash
kubectl get pods -n proyecto-final
# mongo-0, backend-..., audits-api-..., 2 categorias-ubicaciones-api-..., prometheus, grafana, loki, alloy: Running
kubectl get hpa -n proyecto-final   # categorias-ubicaciones-api  cpu: x%/70%  2  5
```

> El script del grupo `kubernetes/levantar_todo.sh` (los 6 microservicios) sigue
> funcionando: ya apunta a `backend/products/k8s/`.

### 2. Exponer el API y Usuarios en tu máquina

En terminales aparte (se quedan corriendo):

```bash
kubectl port-forward -n proyecto-final service/categorias-ubicaciones-service 8000:8000
kubectl port-forward -n proyecto-final service/users-service 8001:8000
```

### 3. Cargar datos de prueba

El script se conecta al Mongo del cluster (lee el Secret y el ConfigMap y abre
su propio port-forward), crea las colecciones del módulo e inserta 10 activos.
Se puede correr varias veces sin duplicar datos.

```bash
cd backend/products
poetry install
poetry run python scripts/seed_activos.py
```

### 4. Probar el API

Todas las rutas de `/activos` piden token. Primero un usuario y el login (la
cookie queda en `cookies.txt`); después, `-b cookies.txt` en cada request:

```bash
curl -X POST http://localhost:8001/usuarios/create -H 'Content-Type: application/json' \
  -d '{"nombre":"Ana","apellido":"Pérez","email":"ana@equipo2.test","role":"Admin","password":"Equipo2-2026"}'
curl -c cookies.txt -X POST http://localhost:8001/auth/token \
  -d 'username=ana@equipo2.test&password=Equipo2-2026'

curl http://localhost:8000/health                      # {"status":"ok","database":"ok"}
curl -b cookies.txt http://localhost:8000/activos      # lista

# Crear (201); guarda el "id" que regresa
curl -b cookies.txt -X POST http://localhost:8000/activos \
  -H 'Content-Type: application/json' \
  -d '{
    "codigo": "TEC-010",
    "nombre": "Monitor Dell 27\"",
    "categoria": {"nombre": "Tecnología"},
    "ubicacion": {"nombre": "Biblioteca", "sede": "Campus Centro", "piso": 1},
    "valor_adquisicion": 5200
  }'

curl -b cookies.txt http://localhost:8000/activos/<id>
curl -b cookies.txt -X PATCH http://localhost:8000/activos/<id>/estado \
  -H 'Content-Type: application/json' -d '{"estado": "prestado"}'   # 200 (otra vez: 409)
curl -b cookies.txt -X DELETE http://localhost:8000/activos/<id>   # 204
curl -b cookies.txt http://localhost:8000/activos/<id>             # 404
```

### 5. Comprobar que el servicio sobrevive a la caída de un pod

```bash
bash backend/products/k8s/demos/demo_resiliencia.sh           # borra un pod del API
bash backend/products/k8s/demos/demo_resiliencia.sh --mongo   # además borra mongo-0
```

Un cliente **dentro del cluster** (un pod con curl que pega al Service, como lo
haría Préstamos) crea un activo y lo pide cada 0.2 s. A los 10 s se borra un pod
del API:

- **Resultado esperado:** todas las respuestas son 200. La otra réplica atiende
  mientras el Deployment crea un pod nuevo para volver a 2.
- **Con `--mongo`:** a los 30 s se borra `mongo-0`. Mientras reinicia hay 503
  controlados (Mongo tiene una sola réplica) y en cuanto vuelve el **mismo
  activo** responde 200: los datos viven en el PVC, no en el pod.

No se usa `kubectl port-forward` para esta prueba: se conecta a **un** pod y se
corta cuando ese pod se borra, aunque el Service siga funcionando.

Evidencia para capturar: la salida del script (resumen de códigos) y, en otra
terminal, `kubectl get pods -n proyecto-final -l app=categorias-ubicaciones -w`
mostrando el pod borrado (`Terminating`) y el nuevo (`Running`).

### Correr en local sin Kubernetes (opcional)

```bash
cd backend/products
poetry run ruff check .                                 # lint
poetry run python -m pytest --cov --cov-fail-under=70   # pruebas con cobertura
docker compose up -d --build      # API + MongoDB en http://localhost:8000
docker compose down -v            # apagar y borrar datos
```

## Kubernetes

Los manifiestos del módulo viven en [`k8s/`](k8s), junto al código. Todos
están en el namespace compartido `proyecto-final` y llevan `app=categorias-ubicaciones`.

### Probes: por qué las dos van a `/health`

`/health` responde **200 mientras el proceso atiende requests, aunque Mongo no
responda** (en ese caso dice `"database": "unreachable"`). Se revisó si conviene
así para cada probe:

| Probe | Pregunta que responde | ¿Conviene que ignore a Mongo? |
| ----- | --------------------- | ----------------------------- |
| **liveness** | ¿Reinicio el contenedor? | **Sí.** Reiniciar el API no arregla Mongo. Si la liveness fallara con Mongo caído, Kubernetes reiniciaría todos los pods en bucle (CrashLoopBackOff) y, cuando Mongo volviera, el API tardaría más en recuperarse. |
| **readiness** | ¿Le mando tráfico? | **Sí, en este caso.** Mongo es uno solo y lo comparten todas las réplicas: si se cae, se caen para todas igual. Si la readiness fallara, el Service quedaría sin pods y los clientes recibirían "connection refused" en lugar del 503 claro (`"La base de datos no está disponible"`) que el API ya responde. Y en cuanto vuelve Mongo, el API responde sin esperar a que la probe lo marque Ready. |

Los tiempos, en [`backend_deployment.yaml`](k8s/backend_deployment.yaml):

| | readiness | liveness | Por qué |
| --- | --- | --- | --- |
| `initialDelaySeconds` | 3 | 15 | El API arranca en ~2 s. La liveness espera más para nunca matar un pod que todavía está arrancando. |
| `periodSeconds` | 5 | 15 | La readiness revisa seguido para sacar o meter rápido un pod del Service; la liveness es más paciente. |
| `timeoutSeconds` | 5 | 5 | **El detalle importante:** `/health` hace ping a Mongo y ese ping espera hasta 3 s (`serverSelectionTimeoutMS=3000`). Con el default (1 s), una caída de Mongo haría fallar las probes y reiniciaría pods sanos. |
| `failureThreshold` | 3 | 3 | Readiness: ~15 s sin responder y sale del Service. Liveness: ~45 s colgado y se reinicia, no por un pico de carga. |

### requests y limits

Medidos con k6 contra el servicio real (un proceso de Uvicorn, el mismo que
corre en cada pod):

| Carga | CPU | Memoria | req/s | p95 |
| ----- | --- | ------- | ----- | --- |
| Reposo | ~0m | 55 Mi | — | — |
| 20 VUs | ~120m | 55 Mi | 22 | 14 ms |
| 60 VUs | ~200m | 59 Mi | 63 | 13 ms |
| 120 VUs | ~310m | 64 Mi | 123 | 13 ms |

| | requests | limits | Por qué |
| --- | --- | --- | --- |
| CPU | `100m` | `500m` | **requests** es lo que el scheduler reserva: con 2 réplicas, a 20 VUs (la carga de los SLOs) cada pod usa ~60m; 100m deja margen. También es la base del HPA (70 % = 70m). **limits** ~1.6× el pico medido a 120 VUs: arriba de eso el pod se estrangula (throttling) y la latencia sube, que es justo lo que el HPA evita agregando pods. |
| Memoria | `128Mi` | `256Mi` | El proceso usa 55–64 Mi y casi no crece con la carga. **requests** con el doble de margen (pool de conexiones de pymongo, fragmentación de Python). **limits** 4×: pasarse de la memoria no estrangula, mata el pod (OOMKilled), así que el margen es mayor. |

Los números se midieron fuera del cluster (servicio real con Mongo y
dependencias simuladas). En kind conviene confirmarlos con la prueba de carga
de Vladimir: `carga/correr_carga.sh carga` guarda `kubectl top pods` cada 15 s
en `top_pods.txt`, y la sección 7 de [`carga/REPORTE.md`](carga/REPORTE.md)
dice cómo pasarlos a estos valores.

### Imagen: etiqueta SHA, nunca `latest`

El Deployment usa `ghcr.io/sergiomdza/categorias-ubicaciones:<sha7>`, el SHA
corto del commit que construyó el pipeline. Con `latest` no se sabe qué versión
está corriendo, `kubectl rollout undo` no regresa a la anterior (la etiqueta es
la misma) y dos nodos pueden tener versiones distintas. Como una etiqueta SHA
nunca cambia, `imagePullPolicy: IfNotPresent` es seguro.

Para desplegar la última imagen publicada:

```bash
bash backend/products/k8s/actualizar_imagen.sh            # busca el último commit de código y verifica la imagen en GHCR
bash backend/products/k8s/actualizar_imagen.sh --aplicar  # además la despliega en el cluster
# commit y push de k8s/backend_deployment.yaml
```

### Alta disponibilidad y rollout sin errores

- **2 réplicas mínimo** repartidas entre los 2 workers (`topologySpreadConstraints`).
- **PodDisruptionBudget** ([`pdb.yaml`](k8s/pdb.yaml)): al menos 1 réplica
  disponible durante un `kubectl drain`.
- **[Extra] Rollout sin errores:** `RollingUpdate` con `maxSurge: 1` y
  `maxUnavailable: 0` (primero arranca un pod nuevo; solo cuando está Ready se
  quita uno viejo), `minReadySeconds: 5`, readiness probe y un `preStop` de 5 s
  (el pod viejo sigue atendiendo mientras el Service deja de mandarle tráfico).
  Demostración, con un cliente que hace requests continuas:

  ```bash
  bash backend/products/k8s/demos/demo_rollout.sh <sha7>   # rollout a otra imagen
  bash backend/products/k8s/demos/demo_rollout.sh          # rollout restart
  # ✅ Rollout sin errores: el cliente recibió 200 en todas sus requests.
  ```

- **Contenedor endurecido:** corre como usuario sin privilegios (UID 10001),
  sin escalar privilegios y sin capabilities.

### [Extra] HorizontalPodAutoscaler

[`hpa.yaml`](k8s/hpa.yaml) escala por CPU entre **2 y 5** réplicas al **70 %**
del request (70m por pod):

- **min 2:** con una sola réplica, borrar el pod o un rollout deja el servicio
  sin nadie que atienda.
- **max 5:** después del API el cuello de botella es Mongo (una réplica) y
  Usuarios; más pods no aumentan la capacidad y solo le quitan CPU al resto del
  cluster (corre en una laptop).
- **70 %:** a 20 VUs cada pod usa ~60m, así que con la carga normal no escala y
  sí escala en cuanto sube. El 30 % restante cubre los ~15 s que tarda en
  arrancar un pod nuevo.
- **Bajada con ventana de 60 s** (el default es 300 s): no sube y baja con cada
  pico, y en la prueba de carga se alcanza a ver el escalado hacia abajo.

Evidencia: mientras corre `bash backend/products/carga/correr_carga.sh estres`
(20 → 120 VUs), en otra terminal:

```bash
kubectl get hpa categorias-ubicaciones-api -n proyecto-final -w
# TARGETS sube de ~30%/70% a >70%/70% y REPLICAS pasa de 2 a 3, 4, 5;
# al terminar la carga, en ~1-3 min regresa a 2.
kubectl get pods -n proyecto-final -l app=categorias-ubicaciones -w
kubectl describe hpa categorias-ubicaciones-api -n proyecto-final | tail -15   # eventos "New size: N"
```

## Autenticación y permisos

Todos los endpoints de `/activos` piden un token válido y permiso del módulo
`PRODUCTOS`. `/`, `/health`, `/metrics` y `/docs` quedan libres.

La dependencia `usuario_actual` de [`auth.py`](auth.py):

1. Toma el token de la cookie `access_token` o del header `Authorization`
   (`Bearer <token>`).
2. Lo valida con `GET http://users-service:8000/auth/validate`
   ([`usuarios_client.py`](usuarios_client.py)). Usuarios hoy solo lee la
   cookie, así que el token se le reenvía como `access_token="Bearer <token>"`.
3. Revisa que el usuario esté activo y que tenga permiso de `PRODUCTOS` para el
   método HTTP. Si Usuarios regresa `"permisos": {"PRODUCTOS": [...]}`, se usa
   eso; mientras no lo regrese, se usa esta tabla por rol:

   | Rol       | Métodos permitidos en PRODUCTOS      |
   | --------- | ------------------------------------ |
   | `Admin`   | GET, POST, PUT, PATCH, DELETE        |
   | `Mod`     | GET, POST, PUT, PATCH                |
   | `Usuario` | GET                                  |

4. Regresa un `UsuarioActual` (`id`, `email`, `nombre`, `apellido`, `rol`,
   `permisos`). Los endpoints lo reciben como `usuario` y su email ya va en los
   logs de crear, actualizar y eliminar (para la auditoría).

| Caso                                              | Respuesta |
| ------------------------------------------------- | --------- |
| Sin token, token inválido o vencido               | 401       |
| Token válido, usuario inactivo o rol sin permiso  | 403       |
| Usuarios no responde, tarda más de 3 s o da 5xx   | 503       |

Cada rechazo deja un log `WARNING` "Acceso rechazado" con `email` (si se
conoce), `motivo` (`sin_token`, `token_invalido`, `usuario_inactivo`,
`sin_permiso`), `status_code`, `method` y `path`. Si el que falla es Usuarios
(503), el log es `ERROR` "Usuarios no disponible: acceso rechazado" con
`destino: "usuarios"`, `motivo` (`timeout`, `sin_conexion` o
`respuesta_invalida`) y `error_detail`: no es culpa del cliente, es una
dependencia caída. El token nunca se escribe en los logs.

Configuración (ConfigMap / docker-compose): `USERS_SERVICE_URL` (default
`http://users-service:8000`) y `USERS_TIMEOUT_SECONDS` (default `3`).

## Integración con Auditoría

Cada cambio del catálogo se registra en **Auditoría & Cumplimiento (Equipo 1)**
con `POST {AUDITORIA_URL}/auditorias` ([`auditoria_client.py`](auditoria_client.py)).

| Operación                          | `accion`          |
| ---------------------------------- | ----------------- |
| `POST /activos`                    | `crear`           |
| `PUT /activos/{id}`                | `modificar`       |
| `DELETE /activos/{id}`             | `eliminar`        |
| `PATCH /activos/{id}/estado`       | `cambiar_estado`  |

El evento lleva `id` (numérico y único), `nombre` (`productos.<accion>`),
`usuario` (email del token), `fecha`, `accion`, `modulo: "productos"` y
`detalle` (id, código, nombre, estado, categoría y ubicación del activo).

**Configuración** (ConfigMap `categorias-ubicaciones-config`):

| Variable                     | Valor                       | Para qué                                     |
| ---------------------------- | --------------------------- | -------------------------------------------- |
| `AUDITORIA_URL`              | `http://audits-service:8001`| Nombre del Service de Auditoría              |
| `AUDITORIA_TIMEOUT_SEGUNDOS` | `2`                         | Timeout de cada intento                      |
| `AUDITORIA_REINTENTOS`       | `2`                         | Reintentos extra, con espera de 0.2 s y 0.4 s |
| `AUDITORIA_MODO`             | `estricto`                  | Qué hacer si Auditoría falla (ver abajo)     |

**Si Auditoría falla:**

- Se reintenta solo cuando es seguro: sin conexión, timeout o error 5xx. El
  reintento manda el mismo `id`, así que si el primer intento sí llegó,
  Auditoría responde 409 y se toma como registrado. Un 4xx no se reintenta.
- **Modo `estricto`** (default): el cambio se **revierte** (no queda ningún
  cambio del catálogo sin su registro) y la API responde con un error
  controlado y un log `ERROR` con `destino`, `motivo` e `intentos`:

  | Causa                               | Código | `motivo`             |
  | ----------------------------------- | ------ | -------------------- |
  | Auditoría tardó más que el timeout  | 504    | `timeout`            |
  | No hay conexión (caída, sin pods)   | 503    | `sin_conexion`       |
  | Auditoría respondió con error       | 502    | `respuesta_invalida` |

  ```json
  {"detail": "No se pudo registrar la operación en Auditoría; no se aplicó ningún cambio",
   "dependencia": "auditoria", "motivo": "sin_conexion"}
  ```

- **Modo `degradado`**: el cambio se conserva y queda un log `ERROR`
  "Auditoría no disponible: operación conservada sin registro" con
  `modo: "degradado"`, para poder reconstruir la bitácora después.

Las lecturas (`GET`) no llaman a Auditoría.

### X-Request-Id

Cada request tiene un id: si llega el encabezado `X-Request-Id` (por ejemplo,
desde Préstamos) se usa ese; si no, se genera. El id:

- aparece como `request_id` en todos los logs de la request;
- se regresa en el encabezado `X-Request-Id` de la respuesta;
- se manda a Auditoría y a Usuarios en las llamadas salientes.

Para seguir una petición en Grafana → Explore → Loki:

```logql
{namespace="proyecto-final"} | json | request_id="<id>"
```

## Logs

Todo lo que el servicio escribe sale por la salida estándar en **JSON, una
línea por evento**, incluyendo los mensajes de Uvicorn. La configuración está en
[`logging_config.py`](logging_config.py) y `main.py` la aplica al arrancar.

```json
{"timestamp": "2026-11-14T23:44:23.379+00:00", "level": "INFO", "service": "categorias-ubicaciones", "logger": "categorias_ubicaciones", "message": "Activo creado", "activo_id": "6af8f257645f8381ea36531c", "codigo": "TEC-900", "status_code": 201, "request_id": "9f1c2a7e4b0d4e5f8a3b6c1d2e7f9a0b", "method": "POST", "path": "/activos", "duration_ms": 4.12}
```

| Campo       | Contenido                                                             |
| ----------- | --------------------------------------------------------------------- |
| `timestamp` | Fecha y hora del evento en UTC (ISO 8601)                             |
| `level`     | `INFO`, `WARNING`, `ERROR` o `CRITICAL`                               |
| `service`   | Nombre del servicio (`SERVICE_NAME`)                                  |
| `logger`    | Quién lo escribió: `categorias_ubicaciones` (nosotros) o `uvicorn.error` |
| `message`   | Qué pasó                                                              |
| `request_id`, `method`, `path`, `duration_ms` | Solo en logs de una request: id de la request (`X-Request-Id`), método, ruta **plantilla** (`/activos/{activo_id}`) y milisegundos desde que llegó la request |
| otros       | Contexto que se pasa en `extra={...}`: `activo_id`, `status_code`...  |
| `exception` | Solo en errores: el traceback completo, dentro del mismo registro     |

`request_id`, `method`, `path` y `duration_ms` los agrega solo el filtro `ContextoRequestFilter`
de `logging_config.py`: el middleware `ContextoRequestMiddleware` guarda la
request en un `ContextVar` y el filtro la lee al escribir cada log. Así los
endpoints solo pasan el contexto de dominio.

- **Uvicorn también escribe en JSON:** le quitamos sus handlers de texto plano y
  sus mensajes (arranque, apagado, errores) pasan por nuestro formatter.
- **El access log de Uvicorn está apagado:** no hay una línea por cada request,
  así que `/health` y `/metrics` no generan ruido.
- **Los errores que tumban el proceso** (por ejemplo, falta una variable de
  entorno) y los warnings de Python también salen en JSON.
- **La URI de MongoDB nunca aparece:** el formatter la reemplaza por
  `mongodb://***` en el mensaje y en el traceback.

### Qué se registra y por qué

Los logs cuentan **qué le pasó a los activos** y **qué salió mal**; cuántas
requests hubo y cuánto tardaron ya lo dicen las métricas.

| Cuándo                                | Nivel     | `message`              | Contexto                                                        |
| ------------------------------------- | --------- | ---------------------- | --------------------------------------------------------------- |
| Arranque del servicio                 | `INFO` (`WARNING` si Mongo no responde) | `Servicio iniciado` | `version`, `database`, `mongo_disponible` (nunca la URI) |
| Apagado del servicio                  | `INFO`    | `Servicio detenido`    | `version`                                                       |
| Migración de estados viejos al arrancar | `INFO` (`ERROR` si falla) | `Estados de activos migrados` | `cambios` (por estado viejo), `total` |
| `POST /activos` crea (201)            | `INFO`    | `Activo creado`        | `activo_id`, `codigo`, `status_code`                            |
| `PUT /activos/{id}` actualiza (200)   | `INFO`    | `Activo actualizado`   | `activo_id`, `codigo`, `estado`, `status_code`                  |
| `DELETE /activos/{id}` elimina (204)  | `INFO`    | `Activo eliminado`     | `activo_id`, `status_code`                                      |
| GET/PUT/DELETE de un ID que no existe | `WARNING` | `Activo no encontrado` | `activo_id`, `operacion`, `status_code: 404`                    |
| Body o query inválido (422)           | `WARNING` | `Validación fallida`   | `operacion`, `errores` (campo + motivo, sin los valores)        |
| Falla de MongoDB (503 o 500)          | `ERROR`   | `Error de MongoDB`     | `operacion`, `error_type`, `mongo_code`, `error_detail` recortado |
| Reintento de una llamada a Auditoría  | `WARNING` | `Reintentando llamada a Auditoría` | `destino`, `accion`, `intento`, `motivo`               |
| Auditoría falla (modo estricto)       | `ERROR`   | `Auditoría no disponible: operación revertida` | `destino`, `motivo`, `intentos`, `duracion_llamada_ms`, `error_detail` |
| Usuarios falla (503)                  | `ERROR`   | `Usuarios no disponible: acceso rechazado` | `destino`, `motivo`, `error_detail`                     |

- **Los cambios al catálogo van en `INFO`** con el `activo_id`, para poder
  reconstruir la historia de un activo sin leer el código.
- **404 y 422 van en `WARNING`, no en `ERROR`:** el servicio funcionó bien, fue
  el cliente el que pidió algo que no existe o mandó datos inválidos.
- **`ERROR` se reserva para fallas nuestras** (MongoDB caído o respondiendo con
  error), que son las que necesitan que alguien actúe. La causa va en el mismo
  JSON, sin traceback de varias líneas.
- **Los GET exitosos no se registran:** las lecturas no cambian nada y se
  repiten mucho; registrarlas sería ruido.
- **El 422 no incluye lo que mandó el cliente:** basta con saber qué campo falló
  y por qué; el body puede ser grande o traer datos que no queremos guardar.

Dos variables de entorno opcionales, definidas en el ConfigMap
`categorias-ubicaciones-config` y en `docker-compose.yaml`:

| Variable       | Valor por defecto        | Para qué sirve                    |
| -------------- | ------------------------ | --------------------------------- |
| `SERVICE_NAME` | `categorias-ubicaciones` | Campo `service` de cada log       |
| `LOG_LEVEL`    | `INFO`                   | Nivel mínimo que se escribe       |

## Métricas y observabilidad

El servicio expone métricas en formato Prometheus en `GET /metrics`. Están
definidas en [`metrics.py`](metrics.py); `main.py` solo llama a
`instrumentar(app)`.

**HTTP** (todas las requests que recibe el servicio):

| Métrica                         | Tipo      | Labels                 |
| ------------------------------- | --------- | ---------------------- |
| `http_requests_total`           | Counter   | `method`, `path`       |
| `http_responses_total`          | Counter   | `path`, `status_code`  |
| `http_request_duration_seconds` | Histogram | `method`, `path`       |
| `http_response_size_bytes`      | Histogram | `method`, `path`       |

**Negocio** (catálogo de activos):

| Métrica                        | Tipo    | Labels y valores posibles                                                                 | Qué responde |
| ------------------------------ | ------- | ----------------------------------------------------------------------------------------- | ------------ |
| `catalogo_operaciones_total`   | Counter | `operacion`: `crear`, `modificar`, `eliminar`, `cambiar_estado` · `resultado`: `ok`, `sin_auditoria`, `revertida`, `conflicto` | ¿Cuántos cambios al catálogo hubo y cuántos se perdieron por Auditoría? |
| `activos_cambios_estado_total` | Counter | `estado`: `prestado` (un préstamo), `libre` (una devolución)                              | ¿Cuántos préstamos y devoluciones hizo Préstamos? |
| `activos_por_estado`           | Gauge   | `estado`: `libre`, `prestado`                                                             | ¿Cuántos activos hay prestados y libres ahora? |

- `resultado` de `catalogo_operaciones_total`: `ok` = guardado y auditado;
  `revertida` = Auditoría falló y el cambio se deshizo (modo estricto);
  `sin_auditoria` = se guardó sin registro (modo degradado); `conflicto` =
  `PATCH /estado` a un estado que ya tenía (409, p. ej. prestar algo prestado).
- **Counter** para lo que solo se acumula (operaciones, préstamos): en Grafana
  se ve con `increase()`/`rate()`. **Gauge** para el inventario, que sube y baja.
- `activos_por_estado` lo actualiza un hilo cada 15 s con un `$group` en Mongo
  (`database.contar_por_estado`), **no** en cada scrape: si Mongo no responde,
  `/metrics` no se queda esperando 3 s y Prometheus no marca el pod como caído.
  Si Mongo falla, la métrica se vacía ("Sin datos") en lugar de mostrar un número
  viejo. Las 2 réplicas leen el mismo Mongo, por eso en Grafana va `max()`, no `sum()`.

**Dependencias** (llamadas salientes a Usuarios y Auditoría):

| Métrica                                 | Tipo      | Labels y valores posibles |
| --------------------------------------- | --------- | ------------------------- |
| `dependencia_llamadas_total`            | Counter   | `destino`: `usuarios`, `auditoria` · `resultado`: `ok`, `token_invalido`, `timeout`, `sin_conexion`, `respuesta_invalida` |
| `dependencia_llamada_duracion_seconds`  | Histogram | `destino` · buckets de 5 ms a 5 s (los timeouts son 2 s y 3 s) |

- Se cuenta **cada intento HTTP**: si Auditoría se reintenta 2 veces, son 3
  llamadas. Así se ven los reintentos en el dashboard.
- `resultado` es el mismo valor que el `motivo` de los logs ERROR, para pasar
  de la métrica al log sin traducir nada.
- `token_invalido` no es una falla de Usuarios: respondió bien que el token no
  sirve. Por eso no cuenta en el "% de llamadas fallidas".

**Labels acotados:** ninguna métrica lleva IDs, emails, códigos de activo ni
nombres de categoría o ubicación (los escribe el usuario): cada valor distinto
sería una serie nueva en Prometheus.

- **`path` es la ruta plantilla** (`/activos/{activo_id}`), nunca el ID real:
  una serie por endpoint, no una por activo. Las rutas que no existen se
  registran como `sin_ruta`.
- **Histogramas** para poder calcular p95/p99 con `histogram_quantile`; un
  promedio esconde las requests lentas. Buckets de tamaño: 100 B a 100 KB.
- **`/health` y `/metrics` también se cuentan.** Los probes de Kubernetes llaman
  a `/health` cada 5 s, así que en los dashboards conviene filtrar
  `path!~"/health|/metrics"`.

### Conectarlo con Prometheus, Loki y Alloy

Prometheus, Grafana, Loki y Alloy corren en el mismo namespace `proyecto-final`
(`kubernetes/monitoring_tools.yaml` y `kubernetes/logging.yaml`) y
`k8s/setup_app.sh` los levanta. Ya traen lo necesario para este módulo:

**Cómo encuentra Prometheus los pods:** el Service
`categorias-ubicaciones-metrics` ([`k8s/observabilidad/metrics_service.yaml`](k8s/observabilidad/metrics_service.yaml))
es headless (`clusterIP: None`), así que su DNS devuelve la IP de cada pod en
lugar de una IP que balancea. El job `categorias-ubicaciones` del ConfigMap de
Prometheus usa `dns_sd_configs` sobre ese nombre y raspa cada réplica por
separado; con un Service normal, los contadores saltarían entre réplicas.
Cuando el HPA agrega réplicas, aparecen solas como targets nuevos.

**Cómo encuentra Alloy los logs:** su `discovery.kubernetes` busca pods en
`proyecto-final` y les pone la etiqueta `app`, así que en Loki basta
`{app="categorias-ubicaciones"}`.

> **Alternativa (stack de clase en `default`):** `prometheus_config.yaml`,
> `alloy_config.yaml`, `alloy_rbac.yaml` y `setup_observabilidad.sh` de
> `k8s/observabilidad/` conectan el módulo a un Prometheus/Alloy que corra en
> el namespace `default`. No hacen falta con `setup_app.sh`; no los apliquen
> junto con `logging.yaml`, porque `alloy_rbac.yaml` redefine su Role `alloy-logs`.

### Verificar

```bash
# Métricas de un pod
kubectl port-forward -n proyecto-final service/categorias-ubicaciones-service 8000:8000
curl -s localhost:8000/metrics | grep ^http_

# Prometheus -> http://localhost:9090/targets
# Debe mostrar el job categorias-ubicaciones con un endpoint en UP por réplica.
kubectl port-forward -n proyecto-final service/prometheus-service 9090:9090

# Grafana -> http://localhost:3000 -> Explore -> Loki
# {app="categorias-ubicaciones"} debe traer logs de todas las réplicas.
kubectl port-forward -n proyecto-final service/grafana-service 3000:3000
```

### Dashboard de Grafana

El dashboard **Categorías & Ubicaciones** está guardado en
[`grafana_dashboard.json`](k8s/observabilidad/grafana_dashboard.json).
Todas sus consultas filtran por `app="categorias-ubicaciones"`, suman las 2
réplicas con `sum by (...)` y dejan fuera `/health` y `/metrics` para que los
probes no tapen el tráfico real.

| Panel                                    | Métrica                         | Consulta principal                                                                                                     |
| ---------------------------------------- | ------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Requests por segundo, por método y ruta  | `http_requests_total`           | `sum by (method, path) (rate(http_requests_total{...}[1m]))`                                                           |
| Respuestas por status code               | `http_responses_total`          | `sum by (status_code) (increase(http_responses_total{...}[1m]))`                                                       |
| Respuestas por ruta y status code        | `http_responses_total`          | `sum by (path, status_code) (increase(http_responses_total{...}[$__range]))`                                           |
| Latencia p50 / p95 / p99                 | `http_request_duration_seconds` | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{...}[5m])))`                          |
| Latencia p95, por método y ruta          | `http_request_duration_seconds` | `histogram_quantile(0.95, sum by (le, method, path) (rate(http_request_duration_seconds_bucket{...}[5m])))`            |
| Tamaño promedio de respuesta             | `http_response_size_bytes`      | `sum by (method, path) (rate(..._sum{...}[5m])) / sum by (method, path) (rate(..._count{...}[5m]))`                    |
| Tamaño de respuesta p95                  | `http_response_size_bytes`      | `histogram_quantile(0.95, sum by (le, method, path) (rate(http_response_size_bytes_bucket{...}[5m])))`                 |
| Logs del servicio (extra)                | Loki                            | `{app="categorias-ubicaciones"}`                                                                                       |

Arriba hay una fila de resumen: réplicas en UP, requests por segundo, latencia
p95 y respuestas 4xx/5xx de los últimos 5 minutos. Debajo, antes de las
métricas HTTP, van las filas del proyecto final:

| Fila         | Panel                                          | Consulta principal |
| ------------ | ---------------------------------------------- | ------------------ |
| SLOs         | SLO latencia p95 (stat) y p95 vs línea de 500 ms | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{...}[5m])))` |
| SLOs         | SLO errores 5xx (stat) y % 5xx vs línea de 1 %  | `100 * (sum(rate(http_responses_total{..., status_code=~"5.."}[5m])) or vector(0)) / sum(rate(http_responses_total{...}[5m]))` |
| Negocio      | Activos por estado (inventario actual)         | `max by (estado) (activos_por_estado{app="categorias-ubicaciones"})` |
| Negocio      | Cambios al catálogo por operación y resultado  | `sum by (operacion, resultado) (increase(catalogo_operaciones_total{...}[1m]))` |
| Negocio      | Préstamos y devoluciones                       | `sum by (estado) (increase(activos_cambios_estado_total{...}[5m]))` |
| Dependencias | Llamadas por segundo, por destino y resultado  | `sum by (destino, resultado) (rate(dependencia_llamadas_total{...}[1m]))` |
| Dependencias | % de llamadas fallidas por destino             | fallidas (`timeout\|sin_conexion\|respuesta_invalida`) / todas, por `destino`, 5 min |
| Dependencias | Latencia p95 de las llamadas, por destino      | `histogram_quantile(0.95, sum by (le, destino) (rate(dependencia_llamada_duracion_seconds_bucket{...}[5m])))` |
| Dependencias | Logs de llamadas fallidas (Loki)               | `{app="categorias-ubicaciones"} \| json \| destino != "" \| level=~"WARNING\|ERROR\|CRITICAL"` |
| Rastreo      | Petición `$request_id` en todos los servicios (Loki) | `{namespace="proyecto-final"} \|= "$request_id"` |

Todas las consultas de Prometheus filtran por `app="categorias-ubicaciones"`.

#### Rastrear una petición entre servicios (request_id)

1. Haz una request y copia el encabezado `X-Request-Id` de la respuesta (o
   manda tú uno):

   ```bash
   curl -si localhost:8000/activos -H "Authorization: Bearer <token>" \
     -H "X-Request-Id: demo-rastreo-001" | grep -i x-request-id
   ```

2. En el dashboard, escribe ese id en el cuadro **request_id** de arriba. El
   panel **Petición … en todos los servicios** muestra las líneas de todos los
   servicios del namespace con ese id; la etiqueta `app` dice de cuál es cada
   una. Con cualquier `GET /activos` aparecen al menos 2 servicios:
   `categorias-ubicaciones` y `users-backend` (la validación del token). En las
   escrituras también se manda a Auditoría.

Se busca como **texto** (`|= "<id>"`) y no como campo JSON porque cada equipo
lo nombra distinto (`request_id` nosotros, `id_peticion` Usuarios). En
Explore → Loki es la misma consulta:

```logql
{namespace="proyecto-final"} |= "demo-rastreo-001"
```

#### Alerta del SLO de errores (extra)

[`grafana_alerta_slo.json`](k8s/observabilidad/grafana_alerta_slo.json)
define una regla de Grafana: **más del 1 % de respuestas 5xx (ventana de 1 min)
durante 2 minutos**, evaluada cada 30 s. Sin tráfico no se dispara
(`noDataState: OK`). Para crearla (o actualizarla) en el Grafana del cluster:

```bash
./backend/products/k8s/observabilidad/crear_alerta_slo.sh
```

El script abre un port-forward a `grafana-service`, toma las credenciales del
Secret `grafana-secret`, busca el datasource de Prometheus y crea la regla en la
carpeta *Equipo 2 · Categorías & Ubicaciones* (Alerting → Alert rules). Para
verla dispararse: `kubectl scale deployment/audits-api -n proyecto-final
--replicas=0`, genera escrituras (todas responden 503) y en 2–3 minutos pasa de
*Normal* a *Pending* y a *Firing*. Al regresar Auditoría a 1 réplica vuelve a
*Normal*.

- **`rate()` en lugar del contador directo:** el contador solo crece y vuelve a
  cero si el pod se reinicia. `rate()` lo convierte en requests por segundo y
  maneja esos reinicios.
- **p95:** el 95% de las requests tardó menos que ese valor. Muestra la
  experiencia de casi todos los usuarios sin que un caso extremo la distorsione.

#### Importarlo

1. Abre Grafana (el usuario y la contraseña están en el Secret `grafana-secret`
   de `monitoring_tools.yaml`):

   ```bash
   kubectl port-forward -n proyecto-final service/grafana-service 3000:3000
   # http://localhost:3000
   ```

2. **Dashboards → New → Import → Upload dashboard JSON file** y elige
   `backend/products/k8s/observabilidad/grafana_dashboard.json`. Luego **Import**.
3. Arriba del dashboard hay dos selectores, **Prometheus** y **Loki**: toman
   solos los datasources del stack de clase. El JSON no trae ningún ID de
   datasource fijo, por eso funciona igual en la máquina de cualquiera.

Los paneles necesitan tráfico para mostrar algo. Con el port-forward del API en
el puerto 8000 (paso 2 de "Levantar todo desde cero"), haz algunas requests
desde `/docs` o con los `curl` del paso 4: crear, listar, obtener, actualizar,
eliminar, un GET del ID borrado (404) y un POST inválido (422). En unos 15
segundos aparecen en el dashboard; el panel de status codes debe mostrar 200,
201, 204, 404 y 422 por separado.

## Contrato OpenAPI

[`contrato/openapi.yaml`](contrato/openapi.yaml) (OpenAPI 3.0, **versión 1.0.0**)
es el contrato con los equipos que consumen este módulo. Solo incluye lo que
ellos usan; el CRUD completo está en `/docs`.

| Consumidor | Operación | Para qué |
| ---------- | --------- | -------- |
| Préstamos (equipo 4) | `GET /activos/{activo_id}` | Validar que el activo existe y está `libre` |
| Préstamos (equipo 4) | `PATCH /activos/{activo_id}/estado` | Prestar (`prestado`) o devolver (`libre`) |
| Reportes | `GET /activos` | Consultar con filtros `estado`, `categoria`, `ubicacion`, `codigo`, `nombre` |

Incluye los esquemas (`Activo`, `CambioEstado`, errores), la seguridad (cookie
`access_token` o `Authorization: Bearer`), el header `X-Request-Id` y todas las
respuestas: 200, 401, 403, 404, 409, 422, 500, 502, 503 y 504, con ejemplos de
cuándo sale cada una.

**El contrato no se puede desfasar del código:**
[`tests/test_contrato_openapi.py`](tests/test_contrato_openapi.py) lo compara
con `main.app.openapi()` (lo que FastAPI genera del código): rutas, métodos,
parámetros, body del PATCH, campos de `Activo` y estados. Si alguien renombra un
filtro o un campo sin actualizar el contrato, el test falla en el pipeline.

```bash
poetry run python -m pytest tests/test_contrato_openapi.py
```

Para verlo como Swagger: pega el archivo en <https://editor.swagger.io>.

**Versionado (SemVer en `info.version`):** MAYOR si se rompe a un consumidor
(quitar o renombrar un campo, ruta o código de respuesta), MENOR si se agrega
algo opcional, PARCHE si solo cambia la documentación. Cada cambio se anota aquí.

| Versión | Cambio |
| ------- | ------ |
| 1.0.0 | Primera versión: `GET /activos`, `GET /activos/{activo_id}`, `PATCH /activos/{activo_id}/estado` |

## Pruebas de carga

Con [k6](https://grafana.com/docs/k6/latest/). Todo está en [`carga/`](carga):

| Archivo | Qué es |
| ------- | ------ |
| [`carga.js`](carga/carga.js) | El script: login, escenario, fases y SLOs |
| [`correr_carga.sh`](carga/correr_carga.sh) | Abre los port-forward, corre k6 y guarda los resultados |
| [`auditoria_caida.sh`](carga/auditoria_caida.sh) | [Extra] La misma carga con Auditoría bajada a 0 réplicas a la mitad |
| [`REPORTE.md`](carga/REPORTE.md) | Plantilla del reporte con los resultados |

### SLOs

| SLO | Umbral (threshold de k6) | Por qué |
| --- | ------------------------ | ------- |
| Latencia de lecturas | `p(95) < 500 ms` | Cada lectura hace 2 saltos: validar el token con Usuarios y consultar Mongo. Es el mismo umbral del panel de SLOs y del runbook. |
| Latencia de escrituras | `p(95) < 1000 ms` | Las escrituras hacen un tercer salto a Auditoría, que tiene reintentos con espera de 0.2 s y 0.4 s; 1 s deja margen para un reintento. |
| Errores 5xx | `< 1 %` | Mismo umbral que la alerta de Grafana. Un 409 al prestar algo ya prestado **no** es error: es la respuesta correcta. |
| Checks | `> 99 %` | Que cada respuesta tenga el código y el contenido esperados. |
| Carga | **20 usuarios virtuales** | Con 0.5–1.5 s de pausa entre acciones son ~15–20 req/s: un pico realista para préstamos y reportes de una escuela, que el kind de una laptop aguanta junto con los demás servicios. |

**p95** = el 95 % de las requests tardó eso o menos; solo el 5 % más lento
tardó más. Se usa en lugar del promedio porque el promedio esconde a los
usuarios que esperan mucho. Un **threshold** de k6 convierte el SLO en un
criterio de aprobado/reprobado: si no se cumple, k6 lo marca con ✗ y termina
con código 99.

### Escenario

Cada usuario virtual repite: elegir una acción al azar con estos pesos,
ejecutarla, revisar la respuesta y esperar de 0.5 a 1.5 s.

| Lecturas (70 %) | | Escrituras (30 %) | |
| --- | --- | --- | --- |
| Listar sin filtro | 15 % | Crear | 8 % |
| Listar con filtro (estado, categoría, ubicación, nombre, código o combinados) | 25 % | Modificar (PUT) | 8 % |
| Ver uno | 30 % | Cambiar estado (prestar/devolver) | 8 % |
| | | Eliminar | 6 % |

- **setup():** crea el usuario `k6.carga@equipo2.test` como Admin en Usuarios (si
  ya existe, lo reutiliza), hace login en `POST /auth/token` y toma el token de
  la cookie `access_token`. Después siembra 40 activos variados (5 categorías, 5
  ubicaciones en 2 sedes, 8 tipos) con un prefijo único de la corrida.
- **teardown():** borra todo lo que tenga ese prefijo, así la prueba no ensucia
  el catálogo.
- Cada request lleva `X-Request-Id: k6-<vu>-<iteración>-<n>`, así se puede
  buscar en Loki: `{app="categorias-ubicaciones"} |= "k6-"`.
- Varios VUs prestan y devuelven los mismos activos al mismo tiempo, como
  varios préstamos reales; los 409 se cuentan en `conflictos_estado`.

| Modo | Fases | Para qué |
| ---- | ----- | -------- |
| `humo` | 1 VU, 30 s | Comprobar que todo funciona antes de la prueba larga |
| `carga` | calentamiento 1 min → 5 VUs · rampa 2 min → 20 VUs · **sostenida 5 min** · bajada 30 s | La prueba oficial de los SLOs (~8.5 min) |
| `estres` | 20 → 40 → 60 → 80 → 100 → 120 VUs, 2 min cada etapa | Encontrar con cuánta carga dejan de cumplirse; el resumen trae un threshold por etapa |
| `auditoria_caida` | 10 VUs, 6 min | [Extra] Lo usa `auditoria_caida.sh` |

### Cómo correrlo

Requisitos: el stack levantado en kind, k6 (`brew install k6`) y
metrics-server para `kubectl top`.

```bash
# Desde la raíz del repo
bash backend/products/carga/correr_carga.sh humo     # 30 s: ¿funciona?
bash backend/products/carga/correr_carga.sh carga    # la prueba de los SLOs
bash backend/products/carga/correr_carga.sh estres   # buscar el punto de quiebre
VUS=40 bash backend/products/carga/correr_carga.sh carga   # otra cantidad de VUs
bash backend/products/carga/auditoria_caida.sh       # [extra] Auditoría caída
```

El script abre `kubectl port-forward` al API (`localhost:8000`) y a Usuarios
(`localhost:8001`) y los cierra al terminar. Si encuentra `prometheus-service`
en el cluster, k6 le manda sus métricas (remote write, `testid=<modo>`). Deja
todo en `carga/resultados/<modo>-<fecha>/`:

- `k6.txt`: la salida de k6, con el resumen y los thresholds al final.
- `resumen.json`: el mismo resumen en JSON.
- `top_pods.txt`: `kubectl top pods` cada 15 s (CPU y memoria de cada pod).

Sin el script (port-forward a mano):

```bash
kubectl port-forward -n proyecto-final svc/categorias-ubicaciones-service 8000:8000 &
kubectl port-forward -n proyecto-final svc/users-service 8001:8000 &
k6 run -e MODO=carga backend/products/carga/carga.js
```

### Qué capturar para el reporte

1. **Resumen de k6:** la parte final de `k6.txt`, con los thresholds en ✓ o ✗.
2. **Grafana durante la carga sostenida:** dashboard *Categorías & Ubicaciones*
   con el rango de tiempo de la prueba; filas **SLOs** (p95 y 5xx) y
   **Dependencias** (latencia de Usuarios y Auditoría).
3. **`kubectl top pods -n proyecto-final`** en la carga sostenida
   (`top_pods.txt`). Los números del API son los que usa Alejandro García
   para los requests/limits.

Con todo eso se llena [`carga/REPORTE.md`](carga/REPORTE.md): si se cumplieron
los SLOs, con cuánta carga dejan de cumplirse, qué se satura primero (CPU del
pod, Mongo, Usuarios o Auditoría) y las specs de la máquina.

## Runbook

Primero el dashboard **Categorías & Ubicaciones**: la fila **SLOs** dice si hay
problema y la fila **Dependencias** casi siempre dice dónde.

| Síntoma | Qué revisar primero | Causa probable | Acción |
| ------- | ------------------- | -------------- | ------ |
| 5xx arriba del 1 % y "% de llamadas fallidas" de `auditoria` en rojo | Panel *Logs de llamadas fallidas*: `Auditoría no disponible` con `motivo` | Auditoría caída (`sin_conexion`) o lenta (`timeout`) | `kubectl get pods -n proyecto-final -l app=audits-api`; si tiene 0 réplicas, `kubectl scale deployment/audits-api -n proyecto-final --replicas=1`. Mientras, `catalogo_operaciones_total{resultado="revertida"}` dice cuántos cambios se rechazaron. |
| Todas las rutas de `/activos` responden 503 y `usuarios` en rojo | Loki: `{app="categorias-ubicaciones"} \| json \| destino="usuarios"` | Usuarios caído o lento: sin él no se valida ningún token | `kubectl get pods -n proyecto-final` (deployment `backend` de Usuarios); escalarlo o revisar sus logs. |
| 503/500 sin errores de dependencias | Loki: `{app="categorias-ubicaciones"} \| json \| message="Error de MongoDB"`; *Activos por estado* en "Sin datos" | MongoDB no disponible | `kubectl get pods -n proyecto-final -l app=mongo`; `kubectl rollout status statefulset/mongo -n proyecto-final`. `/health` responde `"database": "unreachable"`. |
| p95 arriba de 500 ms | *Latencia p95 de las llamadas, por destino* y *Latencia p95, por método y ruta* | Si la p95 de un destino se acerca a su timeout (2 s / 3 s): dependencia lenta. Si no: nuestro pod o Mongo | Dependencia: revisar ese servicio. Propio: `kubectl top pods -n proyecto-final -l app=categorias-ubicaciones` (¿CPU en el límite?) y la ruta más lenta. |
| *Réplicas en UP* menor a 2 | `kubectl get pods -n proyecto-final -l app=categorias-ubicaciones` | Pod reiniciando (liveness) o sin recursos | `kubectl describe pod ...` (eventos, OOMKilled) y `kubectl logs ... --previous`. |

Para seguir una request concreta que falló, copia su `request_id` del log ERROR
y pégalo en el cuadro **request_id** del dashboard (ver *Rastrear una petición
entre servicios*).

## CI/CD

El workflow
[`categorias_ubicaciones_build_image.yaml`](../../.github/workflows/categorias_ubicaciones_build_image.yaml)
corre en cada push a `equipo_2_final` que cambie `backend/products/**` o el
propio workflow (también se puede lanzar a mano desde Actions → *Run workflow*).

```text
Poetry ─► ruff ─► pytest + cobertura ─► build amd64/arm64 ─► Trivy ─► humo en kind ─► publicar en GHCR
                    (≥ 70 %)               (sin publicar)    (CRITICAL)   [extra]       (:<sha7>)
```

Es **un solo job con pasos en orden**: si uno falla, GitHub Actions no ejecuta
los siguientes y la imagen **no se publica**. La imagen se escanea y se prueba
**antes** del push, no después.

### Qué hace cada paso

| # | Paso | Cómo funciona | Si falla |
| - | ---- | ------------- | -------- |
| 1 | **Dependencias** | Instala Poetry 2.3.4 y `poetry install`: las versiones **exactas** de `poetry.lock`, las mismas que en tu máquina y en la imagen. | Lock desactualizado o paquete inexistente. |
| 2 | **Lint (ruff)** | `ruff check .` con las reglas de `pyproject.toml`: errores (F: imports y variables sin usar), estilo PEP 8 (E/W), orden de imports (I), bugs comunes (B) y sintaxis moderna (UP). `--output-format=github` marca cada error en la línea del commit. | Cualquier aviso. Se arregla en local con `poetry run ruff check --fix .`. |
| 3 | **Pruebas + cobertura** | `pytest --cov --cov-fail-under=70`: corre las pruebas midiendo qué líneas del código se ejecutaron (`pytest-cov`). Los tests no cuentan en la cobertura (`[tool.coverage.run]`). Hoy: **132 pruebas, ~91 %**. | Una prueba falla o la cobertura baja de 70 %. |
| 4 | **Build** | `docker buildx` construye la imagen para `linux/amd64` (Windows/Intel y el runner) y `linux/arm64` (Macs M1/M2/M3, con QEMU). `load: true` la deja en el Docker del runner: **todavía no sale a ningún registry**. Usa la caché de GitHub para no reconstruir capas que no cambiaron. | El Dockerfile no construye. |
| 5 | **Trivy** | Escanea las dos imágenes construidas (paquetes de Debian y librerías de Python) contra su base de vulnerabilidades. Falla **solo con CRITICAL que tengan corrección** (`severity: CRITICAL`, `ignore-unfixed: true`, `exit-code: 1`): esas se arreglan actualizando el paquete o la imagen base. Las que no tienen corrección no se pueden arreglar y bloquearían el pipeline para siempre. | Hay una CRITICAL con versión corregida. |
| 6 | **[Extra] Humo en kind** | Crea un cluster kind efímero en el runner, le carga la imagen amd64 y corre [`k8s/smoke_test.sh`](k8s/smoke_test.sh): aplica Mongo y **nuestros manifiestos reales** (solo cambia la línea `image:`), espera el rollout y exige que `/health` diga `"status":"ok"` **y** `"database":"ok"`. Así prueba la imagen, las probes, el securityContext, el Secret y el ConfigMap. | El pod no arranca, no pasa las probes o no se conecta a Mongo (imprime pods, eventos y logs). |
| 7 | **Publicar** | Login a GHCR con el `GITHUB_TOKEN` del workflow y push de las dos plataformas bajo **una sola etiqueta**: `ghcr.io/sergiomdza/categorias-ubicaciones:<sha7>`. Reconstruye desde la caché, así que son las mismas capas que se escanearon. El resumen de la corrida muestra la etiqueta y el digest. | — |

**Etiqueta publicada:** los **7 primeros caracteres del SHA del commit**
(`${GITHUB_SHA::7}`), la misma que muestra `git log --oneline`. Por ejemplo, el
commit `3f9a2c1…` publica `ghcr.io/sergiomdza/categorias-ubicaciones:3f9a2c1`.
**Nunca `latest`**: una etiqueta SHA identifica exactamente qué código corre y
nunca cambia. Es la que usa `k8s/backend_deployment.yaml` (ver
[Kubernetes](#kubernetes)).

**Seguridad del propio pipeline:**

- Cada acción va fijada al **commit exacto** de su versión, no a la etiqueta
  (`uses: dueño/accion@<sha> # vX.Y.Z`). En marzo de 2026 secuestraron casi
  todas las etiquetas de `aquasecurity/trivy-action` para robar credenciales
  (CVE-2026-33634): una etiqueta se puede mover, un commit no.
- `permissions` mínimos: leer el código y escribir paquetes.
- `persist-credentials: false`: el token no se queda guardado en el checkout.

**La primera vez:** el paquete `categorias-ubicaciones` se crea en el primer
push. Si GHCR lo crea **privado**, kind no podrá descargarlo (`ImagePullBackOff`).
El dueño del repo (sergiomdza) debe hacerlo público: GitHub → Packages →
`categorias-ubicaciones` → Package settings → Change visibility → Public.
`k8s/actualizar_imagen.sh` lo detecta y lo avisa.

### Evidencia: una corrida exitosa y una fallida

**Exitosa:** cualquier push con cambios en `backend/products/`. En la pestaña
**Actions** del repo, la corrida *CI/CD Categorías & Ubicaciones* aparece en
verde con los 7 pasos ✓.

- **Captura 1:** la lista de pasos en verde.
- **Captura 2:** el resumen con la etiqueta publicada.
- **Captura 3:** en **Packages → categorias-ubicaciones**, la versión con esa etiqueta.

**Fallida (sin publicar):** un commit temporal con una prueba rota a propósito.

```bash
git switch equipo_2_final && git pull
cat > backend/products/tests/test_pipeline_roto.py <<'EOF'
def test_falla_a_proposito():
    assert 1 + 1 == 3, "prueba rota a propósito para la evidencia del pipeline"
EOF
git add backend/products/tests/test_pipeline_roto.py
git commit -m "Evidencia CI: prueba rota a propósito (se revierte enseguida)"
git push
```

En Actions, la corrida queda en rojo:

- **Captura 4:** *Pruebas con cobertura* ✗, y Build, Trivy, Humo y **Publicar
  aparecen grises (skipped)**.
- **Captura 5:** el log del paso, con `FAILED tests/test_pipeline_roto.py::test_falla_a_proposito`.
- **Captura 6:** prueba de que no se publicó. Esa etiqueta no existe en
  Packages, y por línea de comandos:

  ```bash
  SHA=$(git rev-parse --short=7 HEAD)
  docker manifest inspect ghcr.io/sergiomdza/categorias-ubicaciones:$SHA
  # manifest unknown  -> no se publicó
  ```

Espera a que esa corrida termine en rojo (si haces otro push antes, la cancela) y
después revierte el commit. El revert dispara otra corrida, que vuelve a quedar en verde:

```bash
git revert --no-edit HEAD
git push
```

Desde GitHub Desktop es lo mismo: crear el archivo, *Commit*, *Push origin*;
luego, en *History*, clic derecho al commit → *Revert changes in commit* → *Push*.

## Integrantes

| Integrante                       | Responsabilidad                                     |
| -------------------------------- | --------------------------------------------------- |
| Espinosa Rodríguez Alejandro     | Base del repo, configuración, `database.py`, health |
| Várguez Durán José Emilio        | Modelos Pydantic y CRUD de activos                  |
| Ortega Perera Santiago Martín    | Dockerfile, docker-compose y CI/CD                  |
| García Kuri Alejandro            | Manifiestos de Kubernetes y prueba de persistencia  |
| Gómez Montañez Vladimir Abraham  | Script de datos, documentación y evidencias         |

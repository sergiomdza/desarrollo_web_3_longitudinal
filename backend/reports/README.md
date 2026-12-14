# Módulo Reportes y Analítica (Equipo 3)

Microservicio de **estadísticas de uso** del sistema de gestión de activos institucionales. Hace dos cosas:

- Calcula estadísticas en vivo con los datos de **Préstamos** y **Categorías & Ubicaciones**.
- Guarda reportes: capturados a mano o generados a partir de esas estadísticas.

FastAPI + MongoDB + Poetry, desplegado en Kubernetes (Kind) con la imagen que publica GitHub Actions.

## Entidad: `reporte`

| Campo | Tipo | Descripción |
| --- | --- | --- |
| `id` | string | Lo genera MongoDB (solo en respuestas) |
| `titulo` | string (3–120) | Título |
| `tipo` | enum | `uso_activos`, `prestamos`, `inventario` o `mantenimiento` |
| `descripcion` | string (máx. 500) | Opcional |
| `periodo_inicio`, `periodo_fin` | datetime | Periodo analizado; el fin no puede ser anterior al inicio |
| `generado_por` | string | Autor. En los reportes generados es el email del token |
| `metricas` | `{nombre: número}` | Por ejemplo `total_prestamos` |
| `creado_en` | datetime | Lo asigna el servidor (solo en respuestas) |

Se guarda en la colección `reportes_analitica`.

## Endpoints

| Método | Ruta | Descripción | Token |
| --- | --- | --- | --- |
| `GET` | `/health` | El proceso está vivo (lo usan las probes) | — |
| `GET` | `/metrics` | Métricas de Prometheus | — |
| `GET` | `/reportes` | Lista del más reciente al más antiguo (`tipo`, `skip`, `limit`) | — |
| `GET` | `/reportes/{id}` | Un reporte | — |
| `POST` | `/reportes` | Crea un reporte con datos capturados | Admin, Mod |
| `POST` | `/reportes/generar` | Crea un reporte con métricas calculadas en vivo | Admin, Mod |
| `PUT` | `/reportes/{id}` | Actualiza los campos enviados | Admin, Mod |
| `DELETE` | `/reportes/{id}` | Elimina un reporte | Admin |
| `GET` | `/estadisticas/prestamos` | Por estado y aprobación, vencidos, duración promedio, activos más pedidos | Cualquier rol |
| `GET` | `/estadisticas/activos` | Por estado, categoría y ubicación, valor total, tasa de ocupación | Cualquier rol |
| `GET` | `/estadisticas/resumen` | Las dos anteriores; si falta una dependencia responde parcial | Cualquier rol |

El token es el que emite Usuarios; se acepta en la cookie `access_token` o en `Authorization: Bearer`.
El contrato completo está en [contrato/openapi.yaml](contrato/openapi.yaml). Se genera del código
(`poetry run python -m contrato.exportar`) y una prueba falla si deja de coincidir.

## Integraciones

| Dirección | Módulo | Llamada | Para qué |
| --- | --- | --- | --- |
| Reportes → | Préstamos (Equipo 4) | `GET requests-service:8000/requests` | Estadísticas de préstamos |
| Reportes → | Categorías (Equipo 2) | `GET categorias-ubicaciones-service:8000/activos` | Estadísticas del catálogo |
| Reportes → | Usuarios (Equipo 5) | `GET users-service:8000/auth/validate` | Validar token y rol en las escrituras |
| → Reportes | Ninguno | | |

Todas pasan por [dependencias.py](dependencias.py):

- **Timeout**: 1 s de conexión y 2 s de lectura.
- **Reintentos**: hasta 3 intentos con espera creciente (0.1 s, 0.2 s) y sin empezar otro después de 3 s. Solo se hacen `GET`, que es seguro repetir. Un 401 o 403 no se reintenta.
- **Rastreo**: se propaga `X-Request-Id`; si no llega, se genera. También se devuelve en la respuesta.
- **Errores**: un solo log `ERROR` con `destino`, `motivo` e `intentos`, y esta respuesta:

| Qué pasó con la dependencia | Código | `motivo` |
| --- | --- | --- |
| No hay conexión | 503 | `sin_conexion` |
| Tardó demasiado | 504 | `timeout` |
| Respondió un error o algo fuera de contrato | 502 | `respuesta_invalida` |

```json
{"detail": "El servicio de prestamos no está disponible", "dependencia": "prestamos", "motivo": "sin_conexion", "request_id": "demo-1"}
```

**Degradación controlada.** `/estadisticas/resumen` responde 200 con `"degradado": true` y la parte que sí
obtuvo. `/reportes/generar` no degrada: guardar un reporte con la mitad de los datos sería engañoso.

## Levantar todo desde cero

Requisitos: Docker, [Kind](https://kind.sigs.k8s.io/), `kubectl`, `python3` y bash (en Windows, Git Bash o WSL). Desde `backend/reports`:

```bash
./k8s/levantar.sh            # con la imagen publicada por el pipeline
./k8s/levantar.sh --local    # construyendo la imagen del código actual
```

Crea el cluster `web3` si no existe y despliega MongoDB, metrics-server, las dependencias con las imágenes
publicadas por cada equipo, Reportes con su HPA, los datos de prueba, Prometheus, Grafana, Loki y Alloy, y
el dashboard con su alerta. Tarda unos 3 minutos y se puede repetir.

```bash
kubectl -n proyecto-final port-forward svc/reportes-service 8000:8000   # http://localhost:8000/docs
kubectl -n proyecto-final port-forward svc/grafana-service 3000:3000    # http://localhost:3000 (grafana_admin / web3)
```

### Probar una integración

```bash
kubectl -n proyecto-final port-forward svc/users-service 8001:8000 &
TOKEN=$(curl -s -i -X POST localhost:8001/auth/token -d 'username=reportes.demo@email.com&password=Reportes123' \
  | sed -n 's/.*Bearer \([^"; ]*\).*/\1/p')
curl -H "Authorization: Bearer $TOKEN" -H "X-Request-Id: demo-1" localhost:8000/estadisticas/resumen
```

Para ver el error controlado: `kubectl -n proyecto-final scale deploy/requests-backend --replicas=0`, repetir con
`/estadisticas/prestamos` y regresarla con `--replicas=1`.

## Pruebas unitarias

```bash
poetry install --no-root
poetry run ruff check .
poetry run pytest          # falla si la cobertura baja de 70 %
```

No necesitan MongoDB ni red: Mongo se simula con `mongomock` y los otros módulos con un transporte falso de `httpx`.

## Pruebas de carga y SLOs

| SLO | Valor (50 usuarios virtuales) |
| --- | --- |
| Latencia p95 | < 500 ms |
| Respuestas 5xx | < 1 % |

La justificación está en [carga/SLO.md](carga/SLO.md) y los resultados en [carga/REPORTE.md](carga/REPORTE.md).
Con todo levantado:

```bash
./carga/correr.sh carga               # verifica los SLOs (8.5 min)
./carga/correr.sh dependencia_caida   # tira Préstamos a media prueba y lo regresa (55 s)
./carga/correr.sh actualizacion       # reemplaza los pods con tráfico continuo (2 min)
./carga/correr.sh estres              # escalones de 50 a 200 usuarios (6 min); necesita más de 4 GB en Docker
```

k6 corre como Job dentro del cluster, no hay que instalarlo. Cada prueba guarda su resumen y el consumo de los pods en `carga/resultados/`.

## CI/CD

[`backend_build_image.yaml`](../../.github/workflows/backend_build_image.yaml) corre en cada push a la rama del equipo, en un solo job:

1. Instalar con Poetry → 2. Lint (ruff) → 3. Pruebas y cobertura ≥ 70 % → 4. Construir la imagen →
5. Trivy (falla con vulnerabilidades CRITICAL que tengan corrección) → 6. Prueba de humo en un Kind efímero → 7. Publicar.

Publicar es el último paso, así que si algo falla no hay imagen. El tag es el SHA del commit, para amd64 y arm64.
Para desplegar una versión publicada:

```bash
./k8s/fijar_imagen.sh     # escribe el SHA de HEAD en los manifiestos (verifica que la imagen exista)
./k8s/levantar.sh
```

La prueba de humo también corre en local: `./k8s/humo.sh <imagen>`.

## Observabilidad

Dashboard **Reportes y Analítica (Equipo 3)** en Grafana, filtrado por `app="reportes-backend"`.

| Métrica | Tipo | Labels | Qué dice |
| --- | --- | --- | --- |
| `reportes_creados_total` | Counter | `tipo`, `origen` | Negocio: reportes creados, manuales o generados |
| `estadisticas_consultadas_total` | Counter | `estadistica`, `resultado` | Negocio: estadísticas servidas, completas o degradadas |
| `reportes_almacenados` | Gauge | `tipo` | Negocio: reportes que hay ahora en MongoDB |
| `dependencia_llamadas_total` | Counter | `destino`, `resultado` | Cada intento de llamada a otro módulo |
| `dependencia_duracion_segundos` | Histogram | `destino` | Latencia de esas llamadas |

Además de las métricas HTTP del Proyecto 2. Ningún label lleva IDs.

**Rastrear una petición entre servicios:** toma el `X-Request-Id` de la respuesta y en Explore → Loki usa
`{namespace="proyecto-final"} |= "<request-id>"`, o escríbelo en la variable del dashboard.

**Alerta:** *Reportes: errores 5xx por encima del SLO (1 %)* se dispara si la tasa supera 1 % durante 2 minutos.

## Runbook

Empieza siempre por la fila **SLOs** del dashboard: dice si el problema es de errores o de latencia. Los comandos usan `-n proyecto-final`.

### Una dependencia está caída

- **Síntoma:** suben los 502/503/504 y SLO 2 se pone en rojo.
- **Revisar primero:** panel *Resultado de las llamadas por destino*. El destino con `sin_conexion`, `timeout` o `respuesta_invalida` es el culpable.
- **Confirmar la causa:** `{app="reportes-backend"} | json | level="ERROR" | line_format "{{.destino}} {{.motivo}} {{.error}}"`
- **Acción:**
  - `sin_conexion`: no hay pods listos. `kubectl get deploy`; si tiene 0 réplicas, `kubectl scale deploy/<nombre> --replicas=1`.
  - `timeout` con `error: ConnectTimeout`: casi siempre es lo mismo, acaban de desaparecer sus pods. Revisar `kubectl get deploy` antes de suponer lentitud.
  - `timeout` con `error: ReadTimeout`: está viva pero lenta. `kubectl top pods` y sus logs; `kubectl rollout restart deploy/<nombre>`.
  - `respuesta_invalida`: responde 5xx o cambió su contrato. Buscar el `request_id` en sus logs y avisar a ese equipo.
- **Reportes no necesita reinicio:** se recupera solo cuando vuelve la dependencia.

| `destino` | Deployment | Qué deja de funcionar |
| --- | --- | --- |
| `prestamos` | `requests-backend` | `/estadisticas/prestamos`, generar `prestamos` y `uso_activos` |
| `categorias` | `categorias-ubicaciones-api` | `/estadisticas/activos`, generar `inventario` y `uso_activos` |
| `usuarios` | `backend` | Todas las escrituras. Préstamos y Categorías también dependen de él: si fallan los tres destinos a la vez, empieza aquí |

### MongoDB no está disponible

- **Síntoma:** 503 con `"Base de datos no disponible"` en `/reportes`. Los pods siguen en Ready, a propósito: reiniciarlos no arregla Mongo.
- **Revisar primero:** `{app="reportes-backend"} |= "MongoDB" | json | level="ERROR"`. Ojo: los demás módulos usan el mismo Mongo, así que también aparecerán como dependencias con fallas.
- **Acción:** `kubectl get pod mongo-0`, `kubectl describe pod mongo-0`. Si no regresa solo, `kubectl delete pod mongo-0`: el StatefulSet lo recrea con su mismo volumen y no se pierden datos.

### Latencia alta

- **Síntoma:** SLO 1 en rojo sin errores, o con `timeout`.
- **Revisar primero:** *p95 por ruta*. Si solo suben las `/estadisticas`, mirar *p95 por destino*: la lentitud viene de ahí. Si suben también `/reportes`, es Mongo o nuestros pods.
- **Acción:**
  - Una dependencia lenta: ver la sección anterior.
  - CPU de nuestros pods cerca de 0.5: `kubectl get hpa`; si está en el máximo, subir `maxReplicas` solo si el nodo tiene memoria libre.
  - Todo lento, incluido `kubectl`: el nodo no tiene memoria (`docker stats`). Bajar réplicas o dar más memoria a Docker.

### Pods que se reinician o no arrancan

- **Revisar primero:** `kubectl describe pod <pod>`. `OOMKilled`: subir `limits.memory`. `ImagePullBackOff`: el SHA del Deployment no está publicado; correr `./k8s/fijar_imagen.sh`.
- **Si empezó con una versión nueva:** `kubectl rollout undo deploy/reportes-backend`.

## Estructura

```
backend/reports/
├── main.py              # App, /health y registro de routers
├── config.py            # Variables de entorno
├── database.py          # Conexión a MongoDB
├── dependencias.py      # Llamadas a otros módulos: timeout, reintentos, métricas y errores
├── auth.py              # Token y permisos
├── estadisticas.py      # Cálculos (funciones puras)
├── schemas.py, utils.py # Modelos Pydantic y utilidades
├── metrics.py, logging_config.py, middleware.py, errors.py, lifecycle.py
├── routers/             # reportes.py y estadisticas.py
├── tests/               # Pruebas unitarias
├── contrato/            # openapi.yaml y el script que lo genera
├── carga/               # Scripts de k6, SLO.md, REPORTE.md y resultados/
├── k8s/                 # Manifiestos, levantar.sh, humo.sh, fijar_imagen.sh
│   ├── dependencias/    # Usuarios, Auditoría, Categorías y Préstamos
│   └── observabilidad/  # Dashboard y alerta de Grafana
├── seed_reportes.py, seed_dependencias.py
└── Dockerfile, pyproject.toml, poetry.lock
```

## Integrantes del equipo

| Integrante           | Aportación                                                                        |
| -------------------- | --------------------------------------------------------------------------------- |
| Christian Garcia     | Infraestructura: Dockerfile y manifiestos de Kubernetes                           |
| Daniel Salazar       | Base de la API: Poetry, configuración, conexión a MongoDB, `/health` y `/metrics` |
| Santiago Castellanos | Modelos Pydantic y utilidades                                                     |
| Julio Traconiz       | Endpoints CRUD                                                                    |
| Ruben Avalos         | Script de seed, workflow de CI/CD y documentación                                 |

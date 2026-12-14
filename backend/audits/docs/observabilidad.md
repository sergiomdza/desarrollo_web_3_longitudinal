# Observabilidad, SLO y diagnóstico — Auditorías

Responsable: Juan Felipe (parte 5). Rama: `equipo_1_final`.
Runbook: [runbook.md](runbook.md) · Ensayo de incidente y preguntas de defensa:
[ensayo_incidente.md](ensayo_incidente.md) · Estado de la entrega: [estado_entrega.md](estado_entrega.md).

Este documento separa lo **implementado y probado localmente** de lo **demostrado en el Kind
del equipo**. Lo que requería el cluster se ejecutó el 13-dic en `kind-audits-emiliano`
(evidencias en [`evidencias/emiliano_2026-12-13/`](../evidencias/emiliano_2026-12-13/)).

## 1. Qué se conservó del Proyecto 2

| Pieza | Estado |
|---|---|
| 4 métricas HTTP de `prometheus-fastapi-instrumentator` (`http_requests_total`, `http_request_duration_seconds`, `http_requests_inprogress`, `http_response_size_bytes`) con los mismos nombres y labels (`handler`, `method`, `status`) | sin cambios de nombre/labels |
| Exclusión de `/health` y `/metrics`; rutas sin plantilla ignoradas (sin series por URL arbitraria) | sin cambios |
| Logs JSON de una línea (`app/logging_config.py`), traceback en el campo `error` del mismo registro, redacción de URIs Mongo | sin cambios |
| Service headless `audits-metrics` (un target por réplica) y job `auditorias` del Prometheus compartido con `app="audits-api"` | sin cambios |
| Alloy compartido (`kubernetes/logging.yaml`) recogiendo `app=audits-api` | sin cambios (no se tocó el stack compartido) |
| Dashboard uid `audits-api` | ampliado; los 13 paneles HTTP originales siguen en la última sección |

Único cambio en una métrica existente: el histograma de latencia agrega el bucket `0.3`
a los buckets por defecto de la librería. Nombre y labels son iguales; 0.3 s es el umbral del
SLO-1, así la fracción de peticiones ≤ 300 ms es exacta y no interpolada.

## 2. Métricas de negocio (nuevas)

Código: [`app/observabilidad.py`](../app/observabilidad.py). Se registran una sola vez al importar
el módulo (Python lo cachea): importar la app en las pruebas no duplica series
(`test_importar_la_app_no_duplica_metricas`).

| Métrica | Tipo | Labels (catálogo cerrado) | Series máx. | Cuándo cambia |
|---|---|---|---|---|
| `auditorias_eventos_registrados_total` | Counter | `modulo` × `accion` válidos | 9 | **después** de que `insert_one` confirmó un evento **nuevo** (201) |
| `auditorias_eventos_duplicados_total` | Counter | `modulo` | 3 | reintento idéntico del mismo `id_evento` (200): no es otro evento |
| `auditorias_eventos_rechazados_total` | Counter | `motivo`: `validacion`, `no_autenticado`, `prohibido`, `conflicto_id_evento`, `persistencia_no_disponible`, `autenticacion_no_disponible`, `error_interno`, `otro_4xx`, `otro_5xx` | 9 | `POST /auditorias` que **no** registró el evento |
| `auditorias_mongo_errores_total` | Counter | `operacion` (`registrar_evento`, `listar_eventos`, `obtener_evento`, `crud_historico`, `otra`) × `tipo_error` (6 clases conocidas de PyMongo + `otro`) | 35 | cada `PyMongoError` atendido por la API (todas las rutas) |

Por qué **Counter**: son sucesos que solo se acumulan; en Grafana se usan con `rate()` (por
segundo) o `increase()` (cantidad en una ventana). Un Gauge perdería eventos entre scrapes y
un Histogram no aplica (no se mide una magnitud).

Cardinalidad: total ≤ 56 series de negocio por réplica. **Nunca** son label: `actor_id`,
`recurso_id`, `id_evento`, `id`, `request_id`, URL, mensaje de excepción ni token
(`test_metricas_expuestas_con_labels_acotados` lo comprueba sobre `/metrics`).
Las series de `duplicados` y `rechazados` se crean en 0 al arrancar, para que `rate()` dé 0
y no "sin datos".

Dónde se conectan (puntos pequeños, revisables por sus dueños):

| Archivo (dueño) | Cambio |
|---|---|
| `app/routers/auditorias.py` (Eliam) | tras `repository.crear`: `evento_registrado` si `nuevo`, si no `evento_duplicado`; logs de consulta (`Consulta de auditorías`, `Auditoría consultada`) y WARNING de actor/módulo distinto (causa acotada, sin token) |
| `app/main.py` (compartido) | buckets de latencia + 0.3; `RechazosMiddleware` dentro de `CorrelacionMiddleware`; manejador `PyMongoError` con `destino`, `operacion`, `tipo_error` y contador |

El middleware de rechazos solo mira `POST /auditorias` (ASGI puro, no altera la respuesta). El
motivo sale del código final; el 503 de MongoDB se distingue del 503 de autenticación porque el
manejador de PyMongo marca `request.state.audits_motivo_rechazo`.

## 3. Logs y correlación

- Todos los registros de una petición llevan `request_id` (fábrica de LogRecord de Kevin,
  `ContextVar` por petición: no se mezclan en concurrencia; probado por Kevin con 80 peticiones).
- Recepción/fin: `Petición HTTP atendida` (`correlacion`) con método, ruta, plantilla, estado y duración.
- Creación: `Auditoría creada` / `Auditoría ya registrada` con `modulo`, `accion`, `nuevo`.
- Consulta: `Consulta de auditorías` (filtros `modulo`, `accion`, `filtro_actor: true/false` —el
  valor del actor no se escribe—, `limit`, `offset`, `total`) y `Auditoría consultada`.
- Validación: `Validación fallida` (campos y motivo, sin valores enviados). Token: `Token rechazado`
  con motivo acotado, sin el token. 403 por identidad: `causa` = `actor_distinto` | `modulo_no_autorizado`.
- Falla de MongoDB (ERROR):

```json
{"level": "ERROR", "service": "audits-api", "message": "Error en la operación con MongoDB",
 "request_id": "…", "status_code": 503, "dependencia": "mongodb",
 "destino": "audits-mongo.proyecto-final.svc.cluster.local:27017", "base_datos": "DB_Proyecto",
 "coleccion": "auditorias", "operacion": "registrar_evento", "tipo_error": "ServerSelectionTimeoutError",
 "error": {"type": "...", "message": "...", "stacktrace": "Traceback ..."}}
```

  `destino` se obtiene del texto de `MONGO_URI` quitando usuario, contraseña y parámetros
  (sin resolver DNS); la URI completa nunca se escribe (`test_error_mongo_en_lectura_tiene_destino_y_operacion_sin_credenciales`).
- Simuladores (Kevin): una entrega fallida produce `level=ERROR`, `destino` (URL de
  Auditorías), `causa` y traceback en el mismo registro; los reintentos son `WARNING`.

## 4. Dashboard

Fuente versionada: [`kubernetes/audits/grafana/audits-dashboard.json`](../../../kubernetes/audits/grafana/audits-dashboard.json)
(uid `audits-api`, versión 2). Se importa con:

```bash
bash kubernetes/audits/importar_dashboard_audits.sh   # dashboard + carpeta + reglas de alerta
```

- La variable `app` es una **constante oculta** `audits-api`: todas las consultas Prometheus llevan
  `app="audits-api"` y no se puede cambiar a otro servicio desde la interfaz.
- Datasources por variable (`${datasource}` Prometheus, `${loki}` Loki) y uid del datasource de
  alertas resuelto en la importación: no se fija ningún ID de una instalación personal.

| Sección | Paneles (unidad) |
|---|---|
| SLO | p95 de negocio 5 m (s) · % ≤ 300 ms (%) · tasa 5xx 5 m (%) · presupuesto de error del rango (%) · series p95/p99 y 5xx con línea de umbral |
| Negocio | eventos nuevos/s por módulo de origen (req/s, apilado) · eventos por módulo y acción en el rango · rechazos/s por motivo · reintentos idempotentes/s |
| Operación | réplicas que exponen métricas (`up==1`) · errores de MongoDB/s por operación y tipo · texto con la exención de dependencias · respuestas/s por código |
| Logs (Loki) | logs por nivel/min · errores de audits-api · errores/avisos de los simuladores |
| HTTP (Proyecto 2) | los 13 paneles originales sin cambios |

Consultas clave (correctas para varias réplicas):

```promql
# p95: se SUMAN los buckets de todas las réplicas y después se calcula el cuantil (nunca se promedia p95 por pod)
histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{app="audits-api",handler=~"/auditorias|/auditorias/\\{id\\}"}[5m])))
# tasa 5xx: mismo filtro app en numerador y denominador; /health y /metrics no están instrumentados;
# "or vector(0)": sin 5xx la tasa es 0; sin tráfico no hay denominador y el panel queda sin datos
(sum(rate(http_requests_total{app="audits-api",status=~"5.."}[5m])) or vector(0)) / sum(rate(http_requests_total{app="audits-api"}[5m]))
```

CPU y memoria de pods: el Prometheus compartido no scrapea cAdvisor/kube-state-metrics, así que
no hay panel; se usa `kubectl top pods -n proyecto-final -l app=audits-api` (metrics-server,
responsabilidad de Juan Ake) y se registra en el reporte de carga.

## 5. Dependencias: exención de métricas salientes

El documento del proyecto (sección 2, tabla de dependencias) indica que Auditoría **consume:
Ninguno**, y la sección 3.5 dice que las métricas de llamadas salientes aplican a los demás
módulos y que **"Auditoría queda exento"**. Auditorías no hace llamadas HTTP salientes (Kevin
decidió verificar JWT localmente, sin llamar a Usuarios), así que **no se creó** un contador por
servicio destino ni un histograma de latencia saliente: serían métricas de llamadas que nunca ocurren.

Lo que el dashboard muestra en su lugar para operar:

- **MongoDB** (dependencia de base de datos, no un microservicio): `auditorias_mongo_errores_total`,
  rechazos `persistencia_no_disponible` y 503 en la tasa 5xx.
- **Disponibilidad propia**: réplicas con `up==1`.
- **Auditorías caída vista por un emisor**: logs ERROR de los simuladores en Loki.

Si en el futuro se agrega una llamada HTTP real (p. ej. validar tokens contra Usuarios), esa
llamada sí debe tener contador por destino/resultado e histograma; la exención no se extiende.
**PENDIENTE (profesor):** confirmar el tratamiento del panel genérico de dependencias para Auditorías.

## 6. SLO

Definición versionada por Emiliano en [`carga/slo/slos-v1.json`](../carga/slo/slos-v1.json),
estado **acordado** el 13-dic por Emiliano, Juan Ake y Juan Felipe, antes de la corrida formal. Coherencia con observabilidad:

| SLO | Medición formal (k6, cliente) | Vista operativa (Prometheus, servidor) |
|---|---|---|
| SLO-1 p95 < 300 ms, endpoints de negocio, fase sostenida | `http_req_duration{fase:sostenida, clase:negocio}` p(95) | `histogram_quantile` de los buckets sumados de todas las réplicas, `handler` = `/auditorias` y `/auditorias/{id}`; bucket exacto `le="0.3"` |
| SLO-2 5xx < 1 %, fase sostenida | `tasa_5xx` = 5xx / respuestas recibidas | `5xx / total` del servicio (`app="audits-api"`), sin `/health` ni `/metrics` |

Éxito = cumplir ambos umbrales en la fase sostenida con la carga, mezcla y entorno del JSON
(40 rps, 60 % escrituras de los tres emisores / 40 % lecturas, ≥ 20 000 documentos, k6 en el cluster).

Consulta reproducible de una ventana fija (independiente de la hora en que se consulta):

```bash
bash kubernetes/audits/observabilidad/consultar_slo.sh <inicio UTC> <fin UTC> backend/audits/evidencias/<corrida>/slo_servidor.md
```

Por cada corrida se registra: ventana UTC (de `resumen.json` de k6), commit/imagen medida,
resultado de k6 y de `consultar_slo.sh`, y si cumplió. Corrida formal del 13-dic (40 rps): p95 de negocio 13.75 ms y 0 % 5xx, **cumple**
([resumen](../evidencias/emiliano_2026-12-13/k6/base-formal/resumen.md)).

## 7. EXTRA: alerta ligada al SLO-2

Definición versionada: [`kubernetes/audits/grafana/alertas/audits-slo-reglas.json`](../../../kubernetes/audits/grafana/alertas/audits-slo-reglas.json),
importada por `importar_dashboard_audits.sh` (API de provisioning de Grafana, carpeta
"Auditorías (equipo 1)", grupo `audits-slo`, evaluación cada 30 s).

| Regla | Condición | Pendiente → firing | Sin datos | Recuperación |
|---|---|---|---|---|
| `audits-slo2-5xx` | tasa 5xx (ventana 2 m) **> 1 %** | 2 m sostenidos | `OK` (sin tráfico no se consume presupuesto; la falta de réplicas la cubre la otra regla) | vuelve a Normal cuando la tasa baja de **0.5 %** (histéresis, evita parpadeo) |
| `audits-sin-replicas` | `count(up{app="audits-api"}==1)` **< 1** | 1 m | `Alerting` | al volver una réplica |

No se configuró ningún receptor: Grafana trae su contact point por defecto, sin SMTP en el stack,
así que no sale ninguna notificación a cuentas reales. El estado se ve en *Alerting → Alert rules*.
Si el profesor pide un receptor, se documenta aparte con su autorización.

Procedimiento de prueba (falla controlada, entorno aislado, coordinar con Juan Ake):

```bash
bash kubernetes/audits/importar_dashboard_audits.sh
bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --confirmar
```

El script se niega a correr fuera de un contexto `kind-*`, comprueba la línea base (200 con un
token de lectura de prueba) antes de tocar nada, genera tráfico de lectura autenticado, escala
`statefulset/audits-mongo` a 0 (el PVC se conserva), espera `pending → firing`, mantiene la falla 60 s,
restaura las réplicas originales (también ante Ctrl+C), espera 200 y `Normal`, y guarda en
`backend/audits/evidencias/alerta_slo_<fecha>/` la bitácora, estados cada 10 s, códigos HTTP,
serie Prometheus de la tasa 5xx, errores Mongo y muestra de logs ERROR de Loki. Se complementa
con capturas de Grafana del mismo intervalo.

**Ejecutado en Kind el 14-dic UTC**: pending 01:19:34 → firing 01:21:34 → Normal 01:24:55
([evidencia](../evidencias/emiliano_2026-12-13/mongo_caido_despues_alerta/resumen.md), capturas del historial en el documento de entrega).

## 8. Loki: una petición a través de dos servicios

El Alloy compartido solo recoge pods con `app` en una lista fija que **no** incluye
`simulador-*`. Sin cambiar el stack compartido, se agregó un colector exclusivo de los
simuladores, con las mismas etiquetas y el mismo Loki:

```bash
kubectl apply -f kubernetes/audits/observabilidad/alloy-simuladores.yaml   # solo entorno aislado
bash kubernetes/audits/observabilidad/rastrear_request_id.sh               # genera y rastrea una petición
```

Consultas (Grafana → Explore → Loki):

```logql
# Una petición exacta en AMBOS servicios (el selector incluye los dos labels app; el id va en el JSON)
{namespace="proyecto-final", app=~"audits-api|simulador-.+"} |= "<request_id>" | json | request_id="<request_id>"
# Errores de Auditorías con causa y destino
{app="audits-api"} | json | level=~"ERROR|CRITICAL" | line_format "{{.message}} destino={{.destino}} operacion={{.operacion}} tipo={{.tipo_error}} rid={{.request_id}}"
# Errores de entrega vistos por los emisores simulados
{app=~"simulador-.+"} | json | level="ERROR"
```

**No** usar `{app="audits-api"} | json | request_id=...` para afirmar dos servicios: ese selector
excluye al emisor. Tipo de evidencia: **simulador → Auditorías**; no prueba un backend real de
otro equipo. Ejecutado en Kind: [traza](../evidencias/emiliano_2026-12-13/traza_request_id/resumen.md) y captura de Explore en el documento de entrega.

## 9. Verificaciones realizadas (13-dic-2026)

En un contenedor Linux (Python 3.14.6, Poetry), sin acceso a Docker Hub ni al Kind del equipo:

| Verificación | Resultado |
|---|---|
| `poetry run pytest -m 'not integration'` | ver [estado_entrega.md](estado_entrega.md) (cifras exactas de la última corrida) |
| `ruff check app tests simuladores contrato`, `contrato.sincronizar --verificar` | sin errores; contrato idéntico (no cambió la API) |
| `shellcheck -S warning` de los scripts de `kubernetes/audits/` | sin avisos |
| `promtool check rules` con las expresiones de las alertas | válidas |
| **Ensayo local emulado** (no es Kind ni Grafana): API real ×2 procesos con colección `mongomock` e interruptor de "Mongo caído", simulador de Préstamos real, Prometheus 3.5.0 y Loki 3.5.8 reales, envío de logs con las etiquetas de Alloy | las 31 consultas del dashboard ejecutan y devuelven series; regla equivalente en Prometheus: `pending` a los 30 s, `firing` a los ~2 m 30 s de la falla, `inactive` ~2 m después de restaurar; traza de un `request_id` con 6 líneas en `simulador-prestamos` y `audits-api` en orden; `probar_alerta_slo.sh`, `rastrear_request_id.sh` y `consultar_slo.sh` completos con un `kubectl` simulado |

El ensayo encontró y corrigió un defecto: sin ningún 5xx, `sum(rate(...5xx...))` no devuelve
series y la tasa salía "sin datos" en vez de 0 %; ahora se usa `or vector(0)` en el numerador.
El ensayo **no** valida la API de alertas de Grafana ni la importación real: eso queda para el Kind.

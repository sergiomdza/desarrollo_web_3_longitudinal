# Ensayo de incidente (10 minutos) y preguntas de defensa

Responsable de la dinámica: Juan Felipe. Participan los cinco. Se califica el **diagnóstico**
sostenido con Grafana y Loki, no adivinar la falla por el nombre del comando que la causó.

## 1. Reglas del ensayo

- Entorno: el Kind de pruebas del equipo (`kubectl config current-context` = `kind-*`), con
  audits-api (2 réplicas), Mongo, stack compartido, dashboard/alertas importados y simuladores.
- Tráfico de fondo durante todo el ensayo:
  `MODO=cluster PERFIL=continuo DURACION=40m TASA_CONTINUA=10 bash backend/audits/carga/run_k6.sh`
  (o, sin credenciales de carga, escenarios de los simuladores en bucle).
- Rotación: en cada ronda **una persona provoca** la falla (en otra terminal, sin decirla),
  **una diagnostica** en voz alta compartiendo pantalla y **una cronometra y anota**. La persona que
  diagnostica no ve la terminal de quien provoca.
- Quien diagnostica solo puede usar: dashboard `audits-api`, Alerting, Explore/Loki, `kubectl get/describe/logs/top`
  y el [runbook](runbook.md). Debe decir: síntoma → panel/consulta → hipótesis → comprobación → acción → cómo verificar.
- Al terminar (o a los 10 min) se aplica la recuperación, se verifica en el dashboard y se anota el resultado.

## 2. Banco de fallas (una por ronda; quien provoca elige)

| # | Cómo provocarla (solo quien provoca) | Lo que debería encontrar quien diagnostica | Recuperación |
|---|---|---|---|
| A | `kubectl -n proyecto-final scale statefulset/audits-mongo --replicas=0` | 503, errores Mongo `ServerSelectionTimeoutError`, alerta SLO-2 | escalar a 1 |
| B | `kubectl -n proyecto-final scale deploy/audits-api --replicas=0` | réplicas 0, alerta sin réplicas, errores en logs de simuladores (`causa` conexión) | escalar a 2 |
| C | `kubectl -n proyecto-final delete pod <un pod audits-api>` | réplicas 1 → 2, arranque nuevo en Loki, sin pérdida de datos | ninguna (se recrea) |
| D | `kubectl -n proyecto-final set resources deploy/audits-api --limits=cpu=50m` con carga | p95 alto, CPU en el límite en `kubectl top` | `rollout undo` |
| E | `kubectl -n proyecto-final set image deploy/audits-api audits-api=audits-api:no-existe` | pods nuevos en `ImagePullBackOff`, los viejos siguen sirviendo | `rollout undo` |
| F | cambiar `AUDITS_JWT_AUDIENCE` en `audits-auth-config` + `rollout restart` | rechazos `no_autenticado`, `Token rechazado motivo=audiencia_incorrecta` | restaurar ConfigMap + restart |

Riesgos: ninguna falla borra datos ni toca el PVC. D y E deben revertirse con `rollout undo`
antes de la siguiente ronda. F solo en el entorno aislado.

## 3. Hoja de registro (copiar por ronda)

```text
Ronda: __  Falla (la anota quien provoca al final): __  Diagnostica: __  Cronometra: __
Inicio: __:__  Primer síntoma visto (panel/alerta): ______________  min: __
Consulta Loki usada: ____________________________________________
Hipótesis: ______________________  Comprobación kubectl: ____________________
Acción propuesta: _______________  Verificación: __________________  Fin: __:__  (≤ 10 min: sí/no)
Qué faltó en el runbook o el dashboard: _______________________________________
```

Resultados de las rondas: **PENDIENTE** (se agregan aquí con fecha, nombres y tiempos reales).

## 4. Preguntas de defensa (todos deben poder responderlas)

**p95 y SLO**
1. ¿Qué significa un p95 de 120 ms? — El 95 % de las peticiones tardó ≤ 120 ms; el 5 % restante tardó más. No es un promedio.
2. ¿Por qué no se promedian los p95 de cada pod? — Los percentiles no son aditivos; se suman los buckets de todas las réplicas (`sum by (le)`) y luego se calcula el cuantil.
3. ¿Por qué se agregó el bucket 0.3? — Es el umbral del SLO-1; con él la fracción ≤ 300 ms es exacta y el p95 cerca del umbral no depende de interpolar entre 0.25 y 0.5.
4. ¿Qué diferencia hay entre el p95 de k6 y el del dashboard? — k6 mide en el cliente (incluye red/cola del cliente) y es la medición formal; Prometheus mide en el servidor y sirve para operar y ubicar la causa.
5. ¿Por qué esos SLO? — Los emisores registran tras confirmar su operación y tienen timeouts de 2–5 s con reintentos: 300 ms deja margen; 1 % de 5xx es el presupuesto de error de la ventana (ver `carga/slo/slos-v1.json`).
6. ¿Qué cuenta el denominador de la tasa 5xx? — Todas las respuestas instrumentadas de `app="audits-api"`; `/health` y `/metrics` están excluidos y el scraping no es una petición de la app.

**Contadores, histogramas y cardinalidad**
7. ¿Por qué Counter para eventos? — Solo crecen; `rate`/`increase` dan ritmo o cantidad y toleran reinicios del pod.
8. ¿Qué pasa si se usa `actor_id` como label? — Una serie por actor: cardinalidad sin límite, memoria de Prometheus creciente y consultas lentas. Los labels son catálogos cerrados (≤ 56 series de negocio).
9. ¿Cómo se distingue un reintento de un evento nuevo? — `insert_one` con `_id` = módulo + `id_evento`; si ya existe con los mismos datos es 200 y cuenta en `duplicados`, no en `registrados`.
10. ¿Por qué se cuenta después de persistir? — Para no reportar eventos que Mongo no guardó.

**request_id y logs**
11. ¿Cómo correlacionaron logs entre servicios? — El emisor propaga `X-Request-Id`; Auditorías lo conserva y lo pone en cada log (ContextVar); en Loki se busca con un selector que incluye ambos `app`.
12. ¿`request_id` es lo mismo que `id_evento`? — No: uno es de transporte (una petición HTTP, cambia por intento), el otro de negocio (estable entre reintentos).
13. ¿Cómo se enteran de que la base falló? — 503, `auditorias_mongo_errores_total`, log ERROR con `destino`, `operacion` y traceback, y la alerta SLO-2.

**Dependencias, timeouts y contrato**
14. ¿Por qué Auditorías no tiene métricas salientes? — No llama a otros servicios (tabla de dependencias: consume "Ninguno"; la sección 3.5 lo exime).
15. ¿Qué timeout tiene la API con Mongo? — `MONGO_TIMEOUT_MS` (5 s por defecto, rango 100–30 000) en selección de servidor, conexión y socket: ninguna petición espera indefinidamente.
16. ¿Qué responde un emisor si Auditorías no está? — Error JSON controlado 503/504/502 con `destino` y `causa`, log ERROR y el evento queda pendiente para reintento.
17. ¿Qué rompe el contrato? — Campos extra, fecha sin zona, acción no válida para el módulo (422) o `id_evento` reutilizado con otros datos (409).

**Kubernetes, recursos y HPA** (detalle con Juan Ake)
18. ¿Por qué esos requests/limits? — Respuesta con las mediciones del reporte de carga (`kubectl top` durante la prueba). **PENDIENTE** hasta tener la medición.
19. ¿Qué hace el HPA y por qué esos mínimos/máximos? — **PENDIENTE** de la implementación y prueba de Juan Ake.
20. ¿Por qué `/health` no revisa Mongo? — Para que la liveness no reinicie pods sanos cuando el problema es la base; la caída de Mongo se ve en métricas/alertas.

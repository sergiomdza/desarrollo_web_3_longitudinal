# Reporte de pruebas de carga — Notificaciones (Equipo 6)

**Resultado:** con 30 usuarios virtuales el servicio cumple los dos SLOs, y
los sigue cumpliendo hasta ~200 usuarios virtuales (≈ 370 req/s).
Después de corregir los dos cuellos de botella que encontró la primera prueba,
el p95 bajó de 239 ms a 10.6 ms y el CPU total del servicio y de
MongoDB bajó a menos de la mitad, sin que el HPA tuviera que agregar réplicas.

## SLOs (definidos antes de correr las pruebas)

| SLO | Objetivo | Cómo se mide |
| --- | --- | --- |
| Latencia | p95 < 300 ms con 30 VUs | `http_req_duration` de k6 (todas las rutas) y `histogram_quantile(0.95, http_request_duration_seconds)` en Grafana |
| Errores | 5xx < 1 % | métrica `errores_5xx` de k6 (solo 5xx; los 404/422 provocados no cuentan) y panel "Tasa de errores 5xx" |

## Máquina y entorno

| | |
| --- | --- |
| Equipo | Laptop ASUS de Victor (`compuasusvictor`) |
| CPU | Intel Core i5-11400H, 6 núcleos / 12 hilos, 2.7 GHz |
| Docker | Docker Desktop sobre WSL2, 12 CPUs y 7.4 GiB asignados |
| Kubernetes | Kind v1.36.1: 1 control-plane + 3 workers, namespace `proyecto-final` |
| Fecha | 13 de diciembre de 2026, 22:39–23:31 (hora de CDMX) |
| En el mismo cluster | MongoDB, Usuarios (2 réplicas), Prometheus, Grafana, Loki, Alloy, metrics-server |
| Generador de carga | k6 1.8.3 como Job dentro del cluster (sin port-forward en medio) |

## Escenario (`carga.js`)

- **Mezcla 70 / 30:** 40 % listar con filtros variados, 30 % obtener por ID
  (5 % IDs inexistentes → 404 esperado), 12 % crear (1 de cada 3 se borra
  después), 10 % actualizar o marcar como leída, 8 % eventos de Préstamos.
- **Datos variados:** 20 usuarios reales creados en Usuarios en el `setup`, 5 tipos,
  4 canales, 5 eventos, filtros por estado, tipo, destinatario y paginación.
- **Perfil:** 30 s de calentamiento (0→5 VUs), 1 min de rampa (5→30), 3 min
  sostenidos en 30 VUs y 30 s de bajada. Pausa de 0.3–0.7 s entre acciones.
- Cada request lleva un `X-Request-Id` único (`k6-carga-<vu>-<iter>-<ts>`) para
  rastrearlo en Loki a través de Notificaciones y Usuarios.

## Resultados

| Métrica (30 VUs) | Antes (`a37e846`) | Después (`312be03`) |
| --- | --- | --- |
| p95 de latencia (SLO < 300 ms) | 238.9 ms ✓ | **10.6 ms** ✓ |
| p50 / p99 | 33.0 ms / 450.5 ms | 4.4 ms / 112.6 ms |
| Errores 5xx (SLO < 1 %) | 0.02 % (3 de 12 640) ✓ | **0.007 %** (1 de 13 827) ✓ |
| Throughput | 40.3 req/s | 45.9 req/s |
| p95 `GET /notificaciones` | 243 ms | 15 ms |
| p95 `POST /notificaciones` | 406 ms | 10 ms |
| p95 `POST /eventos/prestamos` | 448 ms | 14 ms |
| Llamadas reales a Usuarios | 2 516 (2 timeouts) | 202 (92.6 % resueltas por la caché) |
| CPU de MongoDB (carga sostenida) | 230 → 613 m, creciendo | 110–143 m, estable |
| CPU por réplica de Notificaciones | 300–500 m (una al límite de 500 m) | 95–112 m |
| Réplicas (HPA) | 2 → 5 | 2 (no necesitó escalar) |
| Memoria por réplica | 47–69 Mi | 57–66 Mi |

Evidencia completa en `resultados/`: `carga-antes-20261213-2239/` y
`carga-despues-20261213-2304/` (salida de k6, CPU/memoria por pod cada 10 s,
réplicas del HPA y latencias por ruta de Prometheus).

### ¿Se cumplieron los SLOs?

Sí, los dos, en ambas corridas con 30 VUs. La primera los cumplió con poco
margen (p95 de 239 ms contra un objetivo de 300 ms) y con una señal de alarma:
el CPU de MongoDB crecía sin parar conforme se acumulaban notificaciones, así
que con más datos el SLO de latencia se habría roto. Después de la corrección
el p95 quedó en 10.6 ms y los recursos se mantuvieron estables.

### ¿Con qué carga dejan de cumplirse?

Con la prueba de estrés (`MODO=estres`, 1 minuto por escalón; resultados en
`resultados/estres-20261213-2311/` y `resultados/estres-alto-20261213-2319/`):

| VUs | Req/s aprox. | p95 | 5xx | ¿Cumple? |
| --- | --- | --- | --- | --- |
| 10 | 20 | 10.5 ms | 0 % | ✓ |
| 25 | 50 | 12.0 ms | 0 % | ✓ |
| 50 | 98 | 15.9 ms | 0 % | ✓ |
| 75 | 144 | 22.0 ms | 0 % | ✓ |
| 100 | 194 | 23.8 ms | 0 % | ✓ |
| 150 | 304 | 36.0 ms | 0 % | ✓ |
| 200 | ~371 | 130.2 ms | 0 % | ✓ |
| **300** | **~515** | **389.3 ms** | 0 % | **✗ latencia** |
| 400 | ~550 | 766.0 ms | 0.003 % | ✗ latencia |

**El SLO de latencia deja de cumplirse entre 200 y 300 VUs (≈ 370–515 req/s)**
en esta laptop. El de errores nunca se rompió: el servicio se vuelve lento,
pero no falla. Entre 300 y 400 VUs el throughput casi no sube (515 → 550 req/s):
el sistema está saturado.

### ¿Qué componente se satura primero?

**MongoDB.** En el escalón de 400 VUs, MongoDB llegó a ~4 CPUs (4074 m),
mientras cada una de las 5 réplicas de Notificaciones (el máximo del HPA)
se quedó en ~0.5 CPU, la mitad de su límite de 1 CPU, y Usuarios casi sin
trabajo (<40 m) gracias a la caché. La memoria nunca fue problema: 47–72 Mi
por réplica. Agregar réplicas de Notificaciones ya no ayuda en ese punto; lo
siguiente sería darle más CPU a MongoDB (no tiene `limits`) o usar réplicas
de lectura.

Un detalle observado: cuando el HPA agrega réplicas a mitad de una prueba,
las nuevas reciben poco tráfico al principio porque k6 reutiliza sus
conexiones (keep-alive) y el Service balancea por conexión, no por petición.

## Cuello de botella encontrado y corregido

La primera corrida mostró dos problemas (evidencia en `resultados/carga-antes-20261213-2239/`):

1. **Listado sin índices.** `GET /notificaciones` filtra por estado, tipo o
   destinatario y ordena por `created_at`, pero solo había índices en `codigo`
   y `prestamo_id`. MongoDB recorría y ordenaba toda la colección en cada
   consulta: su CPU subió de 16 m a 613 m durante los 3 minutos de carga
   sostenida, creciendo con cada notificación nueva.
   **Corrección:** índices compuestos `(estado, created_at)`, `(tipo, created_at)`,
   `(destinatario_id, created_at)` y `(created_at)` en `app/db.py`.
2. **Una llamada a Usuarios en cada escritura.** Crear una notificación o
   procesar un evento esperaba a Usuarios (p95 de esa llamada: 222 ms, y 2
   timeouts que se convirtieron en 504). Por eso `POST /notificaciones` tenía
   p95 de 406 ms.
   **Corrección:** caché en memoria de 60 s del contacto por usuario
   (`USERS_CACHE_SECONDS`, `app/usuarios.py`); solo guarda respuestas exitosas.

Resultado con la misma prueba (`resultados/carga-despues-20261213-2304/`): p95
de 239 → 10.6 ms, CPU de MongoDB de ~600 m → ~130 m, llamadas a Usuarios
−92 %, y el HPA ya no necesitó escalar. La comparación favorece al "antes": la
segunda corrida empezó con ~2 600 notificaciones más en la colección.

## Requests y limits

Valores en `k8s/deployment.yaml`, ajustados con lo medido:

| | Medido | Valor | Por qué |
| --- | --- | --- | --- |
| `requests.cpu` | Reposo 3–10 m; 30 VUs 95–112 m (después) y hasta 300–500 m (antes) | **250m** | Cubre la carga normal con margen; es la base del 70 % del HPA (escala si el promedio pasa de ~175 m) |
| `limits.cpu` | Una réplica se quedó pegada en el límite anterior de 500 m | **1000m** | Un proceso de Uvicorn aprovecha como máximo ~1 CPU; más no sirve, menos lo estrangula |
| `requests.memory` | 47–72 Mi en todas las pruebas | **96Mi** | Lo observado con margen |
| `limits.memory` | Máximo 72 Mi, aun con 400 VUs | **256Mi** | ~3.5× lo observado: picos sin riesgo de `OOMKilled` |

HPA: mínimo 2 (alta disponibilidad), máximo 5 (con 5 réplicas el límite fue
MongoDB, no Notificaciones), objetivo 70 % de CPU.

## Incidente durante las pruebas: memoria de la laptop

La primera vez que se corrió la prueba "después" (22:55, evidencia en
`resultados/carga-interrumpida-20261213-2255/`), la VM de Docker (7.4 GiB) se
quedó sin memoria: el cluster usaba 6.1 GiB porque además seguía corriendo el
stack viejo del Proyecto 2 en el namespace `default`. El nodo dejó de responder
~15 s, la liveness probe de las dos réplicas falló por timeout y Kubernetes
las reinició: es justo lo que la probe debe hacer. Se apagó el stack viejo
(escalado a 0, ~570 MiB libres) y se repitió la prueba completa. Lección: en
una laptop la memoria de Docker es el primer límite real del cluster.

## Usuarios caído durante la carga

`MODO=caida`: 20 VUs constantes durante 8 min; Usuarios escalado a 0 de 23:24:56
a 23:28:57 (evidencia en `resultados/caida-usuarios-20261213-2323/`).

- **Creaciones (`POST /notificaciones`):** fallaron con 504 (timeout de 1.5 s: el
  Service sin endpoints no responde) y 503 (conexión rechazada), siempre con el
  JSON de error controlado y un log `ERROR` con la causa. Fueron 773 respuestas,
  todas dentro de la ventana de caída.
- **Eventos de Préstamos:** 100 % respondieron 200 en modo degradado
  (`contacto_pendiente: true`); `notificaciones_sin_contacto_total` subió en 146
  en 3 minutos.
- **Lecturas, actualizaciones y borrados:** siguieron funcionando, porque no dependen de Usuarios.
- **Alerta:** la tasa de 5xx pasó de 0 % a 10–15 % y se mantuvo ~4.5 min; la regla
  "Notificaciones - SLO errores 5xx > 1 %" pasó a *Firing* y luego a *Resolved*
  (`grafana_alerting_alerts_received_total` firing/resolved).
- **Recuperación:** los pods de Usuarios estuvieron Ready a las 23:29:08 (11 s) y
  los últimos 503 se vieron a las 23:30:00 mientras su proceso terminaba de
  arrancar. Desde las 23:30:30 la tasa de 5xx fue 0 %, sin intervenir
  Notificaciones: ~1.5 min desde que se levantó Usuarios.

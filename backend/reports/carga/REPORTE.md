# Reporte de pruebas de carga

**Máquina:** MacBook con Apple M2 (8 núcleos), 8 GB de RAM, macOS 26.5. Docker 28.4 con 8 CPU y **3.8 GB**
de memoria; Kind 0.33 con 1 control-plane y 2 workers. En esa misma VM corrían otros contenedores ajenos al
proyecto (unos 930 MB) y el propio k6. Los resultados solo se pueden comparar con esta configuración.

**Escenario:** 70 % lecturas y 30 % escrituras sobre 9 endpoints, con filtros, páginas, IDs y cuerpos
variados. Cada usuario virtual (VU) espera de 0.5 a 1.5 s entre acciones. Datos: 5,000 reportes, 300
préstamos y 200 activos al inicio. Los SLOs se definieron antes, en [SLO.md](SLO.md).

## Respuestas

**¿Se cumplieron los SLOs?** Sí, con 50 VUs durante 5 minutos sostenidos.

| SLO | Objetivo | Resultado |
| --- | --- | --- |
| Latencia p95 | < 500 ms | **36 ms** |
| Respuestas 5xx | < 1 % | **0 %** (0 de 19,340) |

La ruta más lenta fue `GET /estadisticas/resumen` (p95 de 88 ms), porque hace dos llamadas a otros módulos.

**¿Con qué carga dejan de cumplirse?** En el escalón de 100 VUs, a unas 65 peticiones por segundo.

| Hora | VUs | Peticiones/s | p95 | 5xx | Réplicas |
| --- | --- | --- | --- | --- | --- |
| 18:31:25 | 50 | 48 | 73 ms | 0 % | 2 |
| 18:32:10 | 100 | 48 | 147 ms | 0 % | 4 |
| 18:32:25 | 100 | 65 | 430 ms | 0 % | 4 |
| 18:32:40 | 100 | 64 | **1.37 s** | 0.2 % | 4 |
| 18:32:55 | 100 | 55 | 4.05 s | **5.1 %** | 4 |

**¿Qué se satura primero?** La **memoria de la VM de Docker**, no nuestro servicio. La memoria disponible bajó
de 349 MB al empezar a 91 MB a las 18:32:32, justo cuando se rompió el SLO, con el swap lleno, y hasta `kubectl` dejó de
responder. Nuestros pods nunca pasaron de 241m de CPU (48 % de su límite) ni de 76 MiB.

Por eso la prueba de estrés se detuvo antes de terminar sus escalones: el límite medido es el de esta laptop.
Con más memoria el servicio debería aguantar más, pero no lo medimos.

## Qué cambiamos con estos datos

| Ajuste | Antes | Después | Motivo |
| --- | --- | --- | --- |
| `requests.cpu` | 100m | 100m | Coincide con el máximo por pod con 50 VUs (107m) |
| Memoria (request / límite) | 128 / 256 Mi | 80 / 160 Mi | Uso real de 45 a 76 MiB; el límite es el doble del máximo |
| `maxReplicas` del HPA | 5 | 3 | Con 50 VUs bastaron 3; con 4 el nodo se quedó sin memoria |

## Cuello de botella: consulta sin índice

`GET /reportes` es la ruta más usada, ordena por fecha y puede filtrar por tipo. `explain()` mostró que Mongo
leía **la colección completa** en cada petición. Se agregaron dos índices: `creado_en` y `tipo + creado_en`.

| Consulta de 20 reportes | Sin índice | Con índice |
| --- | --- | --- |
| Documentos examinados | 10,356 | **20** |
| Mediana (200 consultas) | 4.4 – 5.1 ms | **0.4 ms** |
| p95 (200 consultas) | 12.6 – 12.9 ms | **1.2 – 1.5 ms** |

Los tiempos se midieron en Mongo con los mismos 12,173 documentos, alternando dos rondas de cada caso.

Al repetir la prueba de 50 VUs, la mediana de `GET /reportes` bajó de 4.8 a 3.3 ms. El p95 **general no
mejoró** (36 → 59 ms): subió también en rutas que no usan el índice, lo que apunta a ruido de la máquina. Esa segunda corrida
se cortó a los 4:50, con menos tiempo sostenido, así que tampoco son comparables de forma estricta. La
mejora del índice crece con el número de reportes; con este volumen el tiempo total lo dominan las
llamadas a otros módulos.

## Préstamos caído durante la prueba

20 VUs durante 55 s. Préstamos pasó a 0 réplicas a las 18:51:11 y regresó a las 18:51:32.

- 41 de 956 peticiones (4.3 %) respondieron 503 o 504, **todas** con nuestro JSON de error controlado. Ningún 500.
- La espera máxima fue de 3.4 s: nadie se quedó colgado.
- `/estadisticas/resumen` siguió respondiendo 200 en modo degradado, y las rutas que no usan Préstamos no se afectaron.
- Se recuperó solo, sin reiniciar nada, cuando Préstamos volvió.

## Actualización de imagen con tráfico

10 VUs durante 2 minutos mientras se reemplazaban los pods: **0 errores en 1,174 peticiones**.

## Autoescalado

Con 50 VUs el HPA subió de 2 a 3 réplicas al rebasar el 70 % de CPU y regresó a 2 al terminar la carga.
La tercera réplica recibió poco tráfico (13m de CPU contra unos 70m de las otras): k6 mantiene sus
conexiones abiertas y Kubernetes reparte conexiones, no peticiones.

La evidencia de cada corrida está en [resultados/](resultados/).

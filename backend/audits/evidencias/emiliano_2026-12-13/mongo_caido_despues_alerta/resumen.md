# Alerta SLO-2: disparo y recuperación bajo falla controlada

Resultado: **DEMOSTRADO**

| Momento | UTC |
|---|---|
| Inicio línea base | 2026-12-14T01:17:23Z |
| Falla aplicada (mongo -> 0) | 2026-12-14T01:18:53Z |
| Regla en pending | 2026-12-14T01:19:34Z |
| Regla en firing | 2026-12-14T01:21:34Z |
| Recuperación aplicada | 2026-12-14T01:22:35Z |
| API de nuevo en 200 | 2026-12-14T01:22:44Z |
| Regla de vuelta en Normal | 2026-12-14T01:24:55Z |

Regla: `audits-slo2-5xx` — condición tasa 5xx (ventana 2 m) > 1 % durante 2 m; evaluación
cada 30 s; recuperación por debajo de 0.5 %; sin datos = OK (lo cubre audits-sin-replicas).

Respuestas del tráfico de lectura autenticado (2 req/s):

| Fase | Códigos |
|---|---|
| Línea base | 200: 169 |
| Mongo caído | 200: 1, 503: 327 |
| Recuperación | 200: 245, 503: 15 |

Archivos: entorno.txt, bitacora.txt, trafico.tsv, estados.tsv, regla.json,
serie_tasa_5xx.json, serie_errores_mongo.json, loki_errores_por_minuto.json, loki_muestra_errores.json.

Capturas que deben acompañar esta carpeta (tomarlas con el rango de tiempo de arriba):
Grafana > Alerting > Alert rules (historial de estado de la regla), panel "SLO-2 · Tasa 5xx vs umbral"
y Loki con {app="audits-api"} | json | level="ERROR".

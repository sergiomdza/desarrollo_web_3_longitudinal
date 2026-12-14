# Alerta SLO-2: disparo y recuperación bajo falla controlada

Resultado: **DEMOSTRADO**

| Momento | UTC |
|---|---|
| Inicio línea base | 2026-12-14T01:05:41Z |
| Falla aplicada (mongo -> 0) | 2026-12-14T01:07:11Z |
| Regla en pending | 2026-12-14T01:08:02Z |
| Regla en firing | 2026-12-14T01:10:03Z |
| Recuperación aplicada | 2026-12-14T01:11:03Z |
| API de nuevo en 200 | 2026-12-14T01:11:10Z |
| Regla de vuelta en Normal | 2026-12-14T01:13:02Z |

Regla: `audits-slo2-5xx` — condición tasa 5xx (ventana 2 m) > 1 % durante 2 m; evaluación
cada 30 s; recuperación por debajo de 0.5 %; sin datos = OK (lo cubre audits-sin-replicas).

Respuestas del tráfico de lectura autenticado (2 req/s):

| Fase | Códigos |
|---|---|
| Línea base | 200: 167 |
| Mongo caído | 000: 23, 200: 2, 503: 6 |
| Recuperación | 000: 1, 200: 209 |

Archivos: entorno.txt, bitacora.txt, trafico.tsv, estados.tsv, regla.json,
serie_tasa_5xx.json, serie_errores_mongo.json, loki_errores_por_minuto.json, loki_muestra_errores.json.

Capturas que deben acompañar esta carpeta (tomarlas con el rango de tiempo de arriba):
Grafana > Alerting > Alert rules (historial de estado de la regla), panel "SLO-2 · Tasa 5xx vs umbral"
y Loki con {app="audits-api"} | json | level="ERROR".

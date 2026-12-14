# SLO lado servidor de audits-api: 2026-12-14T00:16:19Z -> 2026-12-14T00:26:19Z (600 s)

| Indicador | Valor | Umbral | Cumple |
|---|---|---|---|
| p95 negocio | 47.9 ms | < 300 ms | sí |
| tasa 5xx | 0.000 % | < 1 % | sí |

| Contexto | Valor |
|---|---|
| peticiones_totales | 6245 |
| peticiones_5xx | 0 |
| p99_negocio_s | 0.3125 |
| fraccion_le_300ms | 0.9896 |
| eventos_nuevos | 3753 |
| reintentos_idempotentes | 0 |
| errores_mongo | 0 |
| replicas_min | 3 |

Consultas exactas (evaluadas en time=fin):
```
peticiones_totales: sum(increase(http_requests_total{app="audits-api"}[600s]))
peticiones_5xx: sum(increase(http_requests_total{app="audits-api",status=~"5.."}[600s])) or vector(0)
tasa_5xx: (sum(increase(http_requests_total{app="audits-api",status=~"5.."}[600s])) or vector(0)) / sum(increase(http_requests_total{app="audits-api"}[600s]))
p95_negocio_s: histogram_quantile(0.95, sum by (le) (increase(http_request_duration_seconds_bucket{app="audits-api",handler=~"/auditorias|/auditorias/\\{id\\}"}[600s])))
p99_negocio_s: histogram_quantile(0.99, sum by (le) (increase(http_request_duration_seconds_bucket{app="audits-api",handler=~"/auditorias|/auditorias/\\{id\\}"}[600s])))
fraccion_le_300ms: sum(increase(http_request_duration_seconds_bucket{app="audits-api",handler=~"/auditorias|/auditorias/\\{id\\}",le="0.3"}[600s])) / sum(increase(http_request_duration_seconds_count{app="audits-api",handler=~"/auditorias|/auditorias/\\{id\\}"}[600s]))
eventos_nuevos: sum(increase(auditorias_eventos_registrados_total{app="audits-api"}[600s])) or vector(0)
reintentos_idempotentes: sum(increase(auditorias_eventos_duplicados_total{app="audits-api"}[600s])) or vector(0)
errores_mongo: sum(increase(auditorias_mongo_errores_total{app="audits-api"}[600s])) or vector(0)
replicas_min: min_over_time((count(up{app="audits-api"} == 1))[600s:15s])
```

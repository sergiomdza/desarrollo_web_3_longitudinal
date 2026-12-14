# Resultado k6 Auditorías — perfil base

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (SLO 1 propuesto)
- SLO v1 (propuesto); umbrales: **NO CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T00:26:41.431Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 33825 |
| p95 todas (ms) | 5268.37 |
| p95 sostenida negocio (ms) | 5346.00 |
| Tasa 5xx (5xx/respuestas) | 0.000 % |
| Tasa errores de transporte | 72.995 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 5474 |
| Reintentos / deduplicados 200 | 18495 / 0 |
| Eventos sin confirmar | 3713 |

| Umbral | Resultado |
|---|---|
| `errores_fixture` count==0 | cumple |
| `tasa_errores_transporte` rate<0.01 | NO cumple |
| `http_req_duration{fase:sostenida,clase:negocio}` p(95)<300 | NO cumple |
| `errores_negocio` count==0 | cumple |
| `tasa_5xx{fase:sostenida}` rate<0.01 | cumple |

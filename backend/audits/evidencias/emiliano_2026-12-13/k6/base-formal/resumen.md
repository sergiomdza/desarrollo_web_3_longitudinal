# Resultado k6 Auditorías — perfil base

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **sí**
- SLO v1 (acordado); umbrales: **CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T01:42:53.740Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 27160 |
| p95 todas (ms) | 13.85 |
| p95 sostenida negocio (ms) | 13.75 |
| Tasa 5xx (5xx/respuestas) | 0.000 % |
| Tasa errores de transporte | 0.000 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 16271 |
| Reintentos / deduplicados 200 | 0 / 0 |
| Eventos sin confirmar | 0 |

| Umbral | Resultado |
|---|---|
| `tasa_5xx{fase:sostenida}` rate<0.01 | cumple |
| `tasa_errores_transporte` rate<0.01 | cumple |
| `errores_fixture` count==0 | cumple |
| `errores_negocio` count==0 | cumple |
| `http_req_duration{fase:sostenida,clase:negocio}` p(95)<300 | cumple |

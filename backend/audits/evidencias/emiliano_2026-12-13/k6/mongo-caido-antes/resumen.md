# Resultado k6 Auditorías — perfil continuo

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil continuo)
- SLO v1 (acordado); umbrales: **NO CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T01:16:23.416Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 21516 |
| p95 todas (ms) | 5001.01 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 7.752 % |
| Tasa errores de transporte | 54.284 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 5313 |
| Reintentos / deduplicados 200 | 9424 / 120 |
| Eventos sin confirmar | 1794 |

| Umbral | Resultado |
|---|---|
| `errores_fixture` count==0 | cumple |
| `eventos_sin_confirmar` count==0 | NO cumple |
| `tasa_errores_transporte` rate<0.01 | NO cumple |
| `http_req_duration{clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx` rate<0.01 | NO cumple |

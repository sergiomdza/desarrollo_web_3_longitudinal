# Resultado k6 Auditorías — perfil estres

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil estres)
- SLO v1 (propuesto); umbrales: **CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T00:27:09.278Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 1 |
| p95 todas (ms) | 0.00 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 0.000 % |
| Tasa errores de transporte | 0.000 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 0 |
| Reintentos / deduplicados 200 | 0 / 0 |
| Eventos sin confirmar | 0 |

| Umbral | Resultado |
|---|---|
| `tasa_errores_transporte` rate<0.5 | cumple |
| `http_req_duration{escalon:150,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx` rate<0.5 | cumple |
| `tasa_5xx{escalon:150}` rate<0.01 | cumple |
| `tasa_5xx{escalon:300}` rate<0.01 | cumple |
| `http_req_duration{escalon:100,clase:negocio}` p(95)<300 | cumple |
| `http_req_duration{escalon:300,clase:negocio}` p(95)<300 | cumple |
| `errores_fixture` count==0 | cumple |
| `tasa_5xx{escalon:250}` rate<0.01 | cumple |
| `tasa_5xx{escalon:400}` rate<0.01 | cumple |
| `http_req_duration{escalon:200,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:200}` rate<0.01 | cumple |
| `http_req_duration{escalon:400,clase:negocio}` p(95)<300 | cumple |
| `http_req_duration{escalon:50,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:350}` rate<0.01 | cumple |
| `http_req_duration{escalon:350,clase:negocio}` p(95)<300 | cumple |
| `errores_negocio` count==0 | cumple |
| `http_req_duration{escalon:250,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:100}` rate<0.01 | cumple |
| `tasa_5xx{escalon:50}` rate<0.01 | cumple |

| Escalón (rps) | Peticiones | p95 (ms) | 5xx | SLO |
|---|---|---|---|---|

Último escalón que cumple: - rps; primer incumplimiento: no alcanzado (subir TASA_MAXIMA).

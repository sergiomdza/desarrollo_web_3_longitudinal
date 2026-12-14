# Resultado k6 Auditorías — perfil estres

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil estres)
- SLO v1 (acordado); umbrales: **NO CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T01:58:01.218Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 225616 |
| p95 todas (ms) | 1955.28 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 50.810 % |
| Tasa errores de transporte | 0.069 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 66837 |
| Reintentos / deduplicados 200 | 90723 / 0 |
| Eventos sin confirmar | 14139 |

| Umbral | Resultado |
|---|---|
| `tasa_5xx{escalon:50}` rate<0.01 | cumple |
| `http_req_duration{escalon:100,clase:negocio}` p(95)<300 | cumple |
| `http_req_duration{escalon:450,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:100}` rate<0.01 | cumple |
| `tasa_5xx{escalon:250}` rate<0.01 | cumple |
| `http_req_duration{escalon:200,clase:negocio}` p(95)<300 | cumple |
| `tasa_errores_transporte` rate<0.5 | cumple |
| `http_req_duration{escalon:350,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:350}` rate<0.01 | NO cumple |
| `tasa_5xx{escalon:500}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:300,clase:negocio}` p(95)<300 | cumple |
| `http_req_duration{escalon:50,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:450}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:600,clase:negocio}` p(95)<300 | cumple |
| `http_req_duration{escalon:400,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:300}` rate<0.01 | cumple |
| `http_req_duration{escalon:250,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:200}` rate<0.01 | cumple |
| `http_req_duration{escalon:150,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:150}` rate<0.01 | cumple |
| `tasa_5xx` rate<0.5 | NO cumple |
| `errores_negocio` count==0 | cumple |
| `tasa_5xx{escalon:400}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:550,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:550}` rate<0.01 | cumple |
| `errores_fixture` count==0 | cumple |
| `tasa_5xx{escalon:600}` rate<0.01 | cumple |
| `http_req_duration{escalon:500,clase:negocio}` p(95)<300 | NO cumple |

| Escalón (rps) | Peticiones | p95 (ms) | 5xx | SLO |
|---|---|---|---|---|
| 50 | 2250 | 39.21 | 0.000 % | cumple |
| 100 | 4500 | 12.84 | 0.000 % | cumple |
| 150 | 6750 | 12.83 | 0.000 % | cumple |
| 200 | 9000 | 13.90 | 0.000 % | cumple |
| 250 | 11250 | 15.18 | 0.000 % | cumple |
| 300 | 13500 | 17.66 | 0.000 % | cumple |
| 350 | 15812 | 961.97 | 2.169 % | NO |
| 400 | 33951 | 2726.41 | 65.006 % | NO |
| 450 | 52221 | 2516.25 | 88.135 % | NO |
| 500 | 21189 | 725.92 | 93.530 % | NO |

Último escalón que cumple: 300 rps; primer incumplimiento: 350 rps.

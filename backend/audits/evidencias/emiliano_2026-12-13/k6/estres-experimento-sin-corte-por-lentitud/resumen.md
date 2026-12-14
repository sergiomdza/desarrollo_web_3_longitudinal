# Resultado k6 Auditorías — perfil estres

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil estres)
- SLO v1 (acordado); umbrales: **NO CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T02:12:05.710Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 198705 |
| p95 todas (ms) | 5000.24 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 50.174 % |
| Tasa errores de transporte | 6.811 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 56434 |
| Reintentos / deduplicados 200 | 82561 / 2392 |
| Eventos sin confirmar | 12330 |

| Umbral | Resultado |
|---|---|
| `tasa_5xx{escalon:250}` rate<0.01 | cumple |
| `http_req_duration{escalon:300,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:600}` rate<0.01 | cumple |
| `http_req_duration{escalon:50,clase:negocio}` p(95)<300 | cumple |
| `http_req_duration{escalon:150,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:100}` rate<0.01 | cumple |
| `tasa_5xx{escalon:550}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:400,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:300}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:500,clase:negocio}` p(95)<300 | NO cumple |
| `http_req_duration{escalon:200,clase:negocio}` p(95)<300 | NO cumple |
| `http_req_duration{escalon:100,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:350}` rate<0.01 | NO cumple |
| `tasa_5xx{escalon:200}` rate<0.01 | cumple |
| `tasa_5xx{escalon:500}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:450,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:450}` rate<0.01 | NO cumple |
| `http_req_duration{escalon:600,clase:negocio}` p(95)<300 | cumple |
| `errores_negocio` count==0 | cumple |
| `tasa_5xx` rate<0.5 | NO cumple |
| `http_req_duration{escalon:350,clase:negocio}` p(95)<300 | NO cumple |
| `errores_fixture` count==0 | cumple |
| `http_req_duration{escalon:550,clase:negocio}` p(95)<300 | NO cumple |
| `tasa_5xx{escalon:150}` rate<0.01 | cumple |
| `http_req_duration{escalon:250,clase:negocio}` p(95)<300 | cumple |
| `tasa_5xx{escalon:400}` rate<0.01 | NO cumple |
| `tasa_5xx{escalon:50}` rate<0.01 | cumple |
| `tasa_errores_transporte` rate<0.5 | cumple |

| Escalón (rps) | Peticiones | p95 (ms) | 5xx | SLO |
|---|---|---|---|---|
| 50 | 2250 | 22.78 | 0.000 % | cumple |
| 100 | 4500 | 21.26 | 0.000 % | cumple |
| 150 | 6750 | 21.85 | 0.000 % | cumple |
| 200 | 9000 | 318.66 | 0.000 % | NO |
| 250 | 11250 | 40.79 | 0.000 % | cumple |
| 300 | 14475 | 5000.18 | 38.587 % | NO |
| 350 | 14060 | 5000.60 | 50.847 % | NO |
| 400 | 23026 | 5000.45 | 72.329 % | NO |
| 450 | 19494 | 5000.56 | 66.628 % | NO |
| 500 | 28988 | 4724.42 | 78.057 % | NO |
| 550 | 23891 | 5000.39 | 80.539 % | NO |

Último escalón que cumple: 250 rps; primer incumplimiento: 200 rps.

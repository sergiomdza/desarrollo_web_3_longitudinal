# Resultado k6 Auditorías — perfil humo

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil humo)
- SLO v1 (propuesto); umbrales: **CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-13T23:54:32.312Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 89 |
| p95 todas (ms) | 267.85 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 0.000 % |
| Tasa errores de transporte | 0.000 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 30 |
| Reintentos / deduplicados 200 | 0 / 0 |
| Eventos sin confirmar | 0 |

| Umbral | Resultado |
|---|---|
| `errores_negocio` count==0 | cumple |
| `errores_fixture` count==0 | cumple |
| `tasa_errores_transporte` rate<0.01 | cumple |

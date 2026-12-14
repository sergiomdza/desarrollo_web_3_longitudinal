# Resultado k6 Auditorías — perfil semilla

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil semilla)
- SLO v1 (propuesto); umbrales: **NO CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-13T23:59:30.728Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 12483 |
| p95 todas (ms) | 1142.35 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 0.000 % |
| Tasa errores de transporte | 22.983 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 9582 |
| Reintentos / deduplicados 200 | 2155 / 2 |
| Eventos sin confirmar | 705 |

| Umbral | Resultado |
|---|---|
| `eventos_sin_confirmar` count==0 | NO cumple |
| `errores_fixture` count==0 | cumple |

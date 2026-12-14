# Resultado k6 Auditorías — perfil semilla

- Tipo de evidencia: carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)
- Corrida formal: **NO** (perfil semilla)
- SLO v1 (propuesto); umbrales: **CUMPLEN**
- Destino: http://audits-service.proyecto-final.svc.cluster.local:8001; fin 2026-12-14T00:47:50.293Z

| Métrica | Valor |
|---|---|
| Peticiones HTTP | 20039 |
| p95 todas (ms) | 58.43 |
| p95 sostenida negocio (ms) | - |
| Tasa 5xx (5xx/respuestas) | 0.000 % |
| Tasa errores de transporte | 0.000 % |
| Errores fixture 401/403/422 | 0 |
| Errores de negocio | 0 |
| Otros 4xx | 0 |
| Eventos creados 201 | 20000 |
| Reintentos / deduplicados 200 | 0 / 0 |
| Eventos sin confirmar | 0 |

| Umbral | Resultado |
|---|---|
| `errores_fixture` count==0 | cumple |
| `eventos_sin_confirmar` count==0 | cumple |

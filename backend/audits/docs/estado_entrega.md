# Estado de la entrega — matriz de requisitos (equipo 1, Auditorías)

Revisión: 13-dic-2026 (corridas en UTC del 14-dic), rama `equipo_1_final`.
Entorno de la verificación integral: Kind `kind-audits-emiliano` (Apple M5, 10 CPU, 24 GB;
Docker 10 CPU / 7.75 GiB), levantado desde cero con `backend/audits/k8s/` según el README.
Evidencias: [`evidencias/emiliano_2026-12-13/`](../evidencias/emiliano_2026-12-13/) y
[`evidencias/juan_ake_2026-12-13/`](../evidencias/juan_ake_2026-12-13/).

**Estados**:
- `DEMOSTRADO`: se ejecutó en el entorno que pide el requisito y la evidencia está guardada.
- `PARCIAL`: hay ejecución, pero falta algo que se indica en la fila.
- `EXTERNO`: depende de otro equipo o del profesor.

Nada se marca cumplido solo por tener archivos.

## Base (85)

| Requisito | Responsable | Evidencia | Estado |
|---|---|---|---|
| Rama del equipo con commits de los 5 integrantes | todos | `git log --format=%an origin/main..equipo_1_final`: Eliam28, Emiliano, JUANITEZ123 (Juan Ake), Juan Felipe Cervantes, Kevin Garabita | DEMOSTRADO |
| Estructura: app/, k8s/, contrato/openapi.yaml, carga/, README | todos | `backend/audits/` | DEMOSTRADO |
| Contrato OpenAPI = API real | Kevin | `poetry run python -m contrato.sincronizar --verificar`; prueba de contrato en `tests/` | DEMOSTRADO |
| Recibir eventos de ≥ 3 módulos y consulta filtrable por módulo y actor | Eliam | `integracion/normal.json`: 3 simuladores en pods distintos → Auditorías por DNS del Service | DEMOSTRADO (los emisores son simuladores; ver la fila EXTERNO más abajo) |
| Timeouts, direcciones por ConfigMap/DNS, X-Request-Id, error controlado 502/503/504 + log ERROR | Kevin / Juan Felipe | `integracion/caida.json` (Auditorías a 0 → 503 controlado en el emisor), `traza_request_id/` | DEMOSTRADO |
| Workflow Poetry → lint → pytest → build → Trivy → publicar; una falla bloquea | Emiliano | runs [49188826105](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49188826105) (éxito) y [49189449029](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49189449029) (falla, no publica) | DEMOSTRADO |
| ≥ 10 pytest con 404, 422 y dependencia fallida; cobertura ≥ 70 % | Emiliano (+ todos) | CI: 199 pruebas, 95.50 %. Local con los cambios del cortocircuito: 186 passed, 21 skipped sin Mongo | DEMOSTRADO |
| Trivy sin CRITICAL corregibles | Emiliano | run 49188826105: 0 CRITICAL | DEMOSTRADO |
| Imagen etiquetada por SHA, Deployment sin `latest` | Emiliano / Juan Ake | `k8s/api.yaml`, `ci/render.sh`, `desplegar.sh --sha` | DEMOSTRADO |
| Probes /health, requests/limits justificados, Secret/ConfigMap, > 1 réplica, datos al recrear el pod | Juan Ake | `kubectl describe deploy audits-api` (captura); [reporte](reporte_rendimiento.md); PVC retenido | DEMOSTRADO |
| 2 métricas de negocio con labels acotados | Juan Felipe | `app/observabilidad.py`; panel del dashboard durante la carga | DEMOSTRADO |
| Métricas salientes (exento: Auditorías no llama a otros módulos) | Juan Felipe | `docs/observabilidad.md` §5 | EXTERNO: falta que el profesor acepte la exención |
| Dashboard con negocio, dependencias y SLO (p95 y 5xx) | Juan Felipe | capturas de Grafana durante la base formal | DEMOSTRADO |
| Loki: una petición en ≥ 2 servicios con su request_id | Juan Felipe / Kevin | `traza_request_id/` + captura de Explore | DEMOSTRADO |
| Logs de fallas en JSON con causa y nivel, sin credenciales | Juan Felipe / Kevin | `mongo_caido_*/loki_muestra_errores.json` | DEMOSTRADO |
| k6 en carga/ con lecturas y escrituras, por fases | Emiliano | `carga/` | DEMOSTRADO |
| ≥ 2 SLO definidos **antes** de medir | Emiliano, Juan Ake, Juan Felipe | `carga/slo/slos-v1.json` en estado `acordado` (commit `f97fa36`, previo a la base formal) | DEMOSTRADO |
| Carga en Kind: resultado, dashboard durante la prueba, CPU/memoria, reporte y hardware | Emiliano / Juan Ake | `k6/base-formal/`: p95 13.75 ms, 0 % 5xx a 40 rps. Estrés: cumple hasta 300 rps, falla desde 350; satura MongoDB primero ([reporte](reporte_rendimiento.md)) | DEMOSTRADO |
| README completo (arranque desde cero con observabilidad, integraciones, pruebas, SLO, runbook, integrantes) | todos | `backend/audits/README.md` | DEMOSTRADO (comandos verificados en Kind) |
| Runbook por falla probable | Juan Felipe | `docs/runbook.md`; el caso "Mongo caído" se recorrió en Kind | DEMOSTRADO |
| Ensayo de incidente y defensa oral | todos | `docs/ensayo_incidente.md` | PENDIENTE: es presencial |
| Documento de evidencias (Word) | todos | Se entrega fuera de Git (Teams); contiene las capturas reales del 13-dic | DEMOSTRADO |

## Extras (15)

| Extra | Responsable | Evidencia | Estado |
|---|---|---|---|
| Carga con dependencia caída y recuperación | Emiliano / Juan Ake | `k6/mongo-caido-antes/` (54.28 % de errores de transporte) frente a `k6/mongo-caido-despues/` (0.011 %, 503 controlado); recuperación sin reiniciar la API | DEMOSTRADO; EXTERNO: falta que el profesor acepte MongoDB como "dependencia" |
| Cuello de botella corregido con antes/después | Emiliano | cortocircuito `app/disponibilidad.py`: errores de transporte 54.28 % → 0.011 % con Mongo caído. Un ajuste posterior se midió, empeoró el estrés y se revirtió ([reporte](reporte_rendimiento.md)) | DEMOSTRADO |
| Alerta Grafana ligada al SLO, disparada de verdad | Juan Felipe | `mongo_caido_despues_alerta/`: pending → firing → Normal + captura del historial | DEMOSTRADO |
| Humo en Kind efímero dentro del pipeline | Emiliano | run 49188826105 (amd64 y arm64) | DEMOSTRADO |
| HPA con subida y bajada | Juan Ake | `juan_ake_2026-12-13/hpa/` (2→4→3→2); en el estrés del 13-dic subió de 2 a 4 | DEMOSTRADO |
| Rollout sin errores bajo tráfico continuo | Juan Ake | `juan_ake_2026-12-13/rollout/`: 6 327 requests, 0 errores | DEMOSTRADO |
| Reintentos con espera creciente | Kevin | `simuladores/cliente_auditorias.py`; reintentos visibles en `integracion/caida.json` | DEMOSTRADO (en los emisores simulados) |
| Token emitido por Usuarios | Kevin | `app/autenticacion.py`, `docs/integracion.md` §3 | EXTERNO: el token real de Usuarios todavía no es compatible |

## Qué no depende de este repositorio

- Los emisores reales (Usuarios, Productos, Préstamos) se representan con simuladores, cuyo contrato está versionado.
- El JWT del módulo Usuarios real.
- Que el profesor acepte dos equivalencias: la exención de métricas salientes y MongoDB como "dependencia caída".
- Que cada integrante repita el arranque desde cero en su máquina; el checklist está en el README.

# Estado de la entrega — matriz de requisitos (equipo 1, Auditorías)

Coordina: Juan Felipe. Cada responsable confirma su fila y aporta su evidencia; esta matriz no
sustituye sus documentos. Revisión: 13-dic-2026 sobre `equipo_1_final` (commit base `6e6720b` +
cambios locales de observabilidad sin commit al momento de escribir).

**Estados**: `DEMOSTRADO` = ejecutado en el entorno que pide el requisito, con evidencia guardada ·
`PROBADO LOCAL` = implementado y verificado fuera del Kind del equipo (pruebas, procesos locales) ·
`IMPLEMENTADO` = existe, sin ejecución verificada · `PENDIENTE` = falta implementación o ejecución.
Nada se marca cumplido solo por tener archivos.

## Base (85)

| Requisito | Responsable | Archivo | Comando | Evidencia | Estado |
|---|---|---|---|---|---|
| Rama del equipo, commits de los 5 con mensajes descriptivos | todos | historial de `equipo_1_final` | `git log --format='%an %s' origin/main..equipo_1_final` | — | PENDIENTE: commits de cada integrante y push autorizado |
| Estructura mínima: app/, k8s/, contrato/openapi.yaml, carga/, README | todos | `backend/audits/` | `ls backend/audits` | — | PENDIENTE: falta `backend/audits/k8s/` (Juan Ake; fuente única de manifiestos) |
| Contrato OpenAPI versionado = API real | Kevin | `contrato/openapi.yaml` | `poetry run python -m contrato.sincronizar --verificar` | `docs/integracion.md` §6 | PROBADO LOCAL (idéntico tras los cambios de observabilidad, 13-dic) |
| Recibir eventos de ≥ 3 módulos y consulta filtrable por módulo y actor | Eliam | `app/routers/auditorias.py`, `app/repository.py` | `poetry run pytest` | `docs/api_mongodb.md`, `evidencias/integracion_local_2026-12-12/` | PROBADO LOCAL (procesos separados, simulador → Auditorías); Kind PENDIENTE |
| Timeouts explícitos, direcciones por ConfigMap/DNS, X-Request-Id propagado, error controlado 502/503/504 + log ERROR | Kevin | `simuladores/`, `app/correlacion.py`, `app/database.py` | `poetry run python -m simuladores.demo_local` | `evidencias/integracion_local_2026-12-12/` | PROBADO LOCAL (simuladores); emisores reales de otros equipos PENDIENTE (fuera de nuestro control) |
| Workflow: Poetry → lint → pytest → build → Trivy → publicar; falla bloquea | Emiliano | `.github/workflows/cicd_equipo_1_audits.yaml` | push a `equipo_1_final` | `docs/calidad_cicd.md` | IMPLEMENTADO; run exitoso y fallido en Actions PENDIENTE |
| ≥ 10 pytest con 404, 422 y dependencia fallida (mock); cobertura ≥ 70 % | Emiliano (+ todos) | `tests/` | `poetry run pytest -m 'not integration' --cov` | 173 pasaron, cobertura 88.95 % (13-dic, contenedor Linux, Py 3.14.6) | PROBADO LOCAL; con Mongo de integración en este entorno: 21 omitidas (sin Docker Hub); CI PENDIENTE |
| Trivy CRITICAL corregibles | Emiliano | workflow | Actions | — | PENDIENTE (run) |
| Imagen por SHA, Deployment sin `latest` | Emiliano / Juan Ake | `ci/render.sh`; `kubernetes/audits/backend_deployment.yaml` aún dice `main-latest` | `bash ci/render.sh --sha <sha>` | — | PENDIENTE: manifiesto final con SHA (Juan Ake) |
| Probes /health, requests/limits justificados, Secret/ConfigMap, > 1 réplica, datos al recrear pod | Juan Ake | `backend/audits/k8s/` (por crear) | `kubectl describe deploy audits-api` | — | PENDIENTE: limits sin medir; probes existen en el manifiesto previo |
| 2 métricas de negocio, labels acotados | Juan Felipe | `app/observabilidad.py` | `poetry run pytest tests/test_observabilidad.py` | 4 contadores, ≤ 56 series; 20 pruebas | PROBADO LOCAL; captura en Kind PENDIENTE |
| Métricas salientes (exento) documentado | Juan Felipe | `docs/observabilidad.md` §5 | — | — | IMPLEMENTADO (documentado); aceptación del profesor PENDIENTE |
| Dashboard con negocio, dependencias y SLO (p95 y 5xx) filtrado por app | Juan Felipe | `kubernetes/audits/grafana/audits-dashboard.json` | `bash kubernetes/audits/importar_dashboard_audits.sh` | 31 consultas ejecutadas en ensayo local con Prometheus/Loki reales | PROBADO LOCAL (consultas); importación en Grafana del Kind y captura durante carga PENDIENTE |
| Loki: una petición en ≥ 2 servicios con su request_id | Juan Felipe + Kevin | `kubernetes/audits/observabilidad/rastrear_request_id.sh`, `alloy-simuladores.yaml` | `bash kubernetes/audits/observabilidad/rastrear_request_id.sh` | archivo jsonl local de Kevin (12-dic, no Loki); ensayo local con Loki real (13-dic) | PROBADO LOCAL; captura en el Loki del Kind PENDIENTE |
| Logs de fallas JSON con causa, nivel y sin credenciales | Juan Felipe / Kevin | `app/logging_config.py`, `app/main.py`, simuladores | `pytest tests/test_observabilidad.py tests/test_correlacion.py` | pruebas sin credenciales en logs | PROBADO LOCAL |
| Carga: k6 en carga/, mezcla lecturas/escrituras, fases | Emiliano | `carga/` | `bash carga/run_k6.sh` | `carga/README.md` §7 (validación del script) | IMPLEMENTADO; corrida en Kind PENDIENTE |
| ≥ 2 SLO definidos **antes** de medir | Emiliano, Juan Ake, Juan Felipe | `carga/slo/slos-v1.json` (estado `propuesto`) | — | — | PENDIENTE: acuerdo y firma (`estado: acordado`) |
| Ejecución en Kind: resultado, dashboard durante la prueba, CPU/memoria, reporte (¿cumple?, ¿con qué carga deja de cumplir?, ¿qué satura primero?), hardware | Juan Ake (+ Emiliano, Juan Felipe) | `carga/resultados/` → `evidencias/` | `run_k6.sh`, `consultar_slo.sh <ini> <fin>` | — | PENDIENTE |
| README completo (descripción, endpoints, integraciones, arranque desde cero con observabilidad, pruebas, SLO, runbook, integrantes) | todos (coordina Juan Felipe) | `backend/audits/README.md` | — | — | IMPLEMENTADO parcial; arranque final depende de `k8s/` |
| Runbook por falla probable con panel/consulta y acción | Juan Felipe | `docs/runbook.md` | — | — | IMPLEMENTADO; recorrido en Kind PENDIENTE |
| Ensayo de incidente (10 min) y defensa oral | todos (dinámica: Juan Felipe) | `docs/ensayo_incidente.md` | — | — | PENDIENTE (rondas reales) |
| Word de evidencias en Teams | todos (integra Juan Felipe) | `evidencias/Evidencias_Auditorias_equipo1_BORRADOR.docx` | — | borrador con huecos marcados | PENDIENTE: capturas reales; no se sube a Teams sin indicación |

## Extras (15)

| Extra | Responsable | Archivo | Comando | Evidencia | Estado |
|---|---|---|---|---|---|
| Reintentos con espera creciente / degradación controlada | Kevin | `simuladores/cliente_auditorias.py` | `simuladores.demo_local` | `evidencias/integracion_local_2026-12-12/` | PROBADO LOCAL en simuladores; Auditorías no tiene llamadas salientes que reintentar. Aceptación del profesor PENDIENTE |
| Autenticación con token emitido por Usuarios | Kevin | `app/autenticacion.py` | — | `docs/integracion.md` §3 | PENDIENTE: el token real de Usuarios hoy no es compatible; el emisor de prueba no acredita el extra |
| Humo en Kind efímero dentro del pipeline | Emiliano | `ci/smoke_kind.sh` | Actions | — | IMPLEMENTADO; run PENDIENTE |
| HPA con subida y bajada | Juan Ake | — | — | — | PENDIENTE |
| Rollout sin errores bajo tráfico continuo | Juan Ake | — | `PERFIL=continuo` + `ci/render.sh` | — | PENDIENTE |
| Alerta Grafana ligada a SLO que se dispara de verdad | Juan Felipe (+ Juan Ake) | `kubernetes/audits/grafana/alertas/audits-slo-reglas.json`, `kubernetes/audits/observabilidad/probar_alerta_slo.sh` | `bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --confirmar` | ensayo local: regla equivalente en Prometheus pasó a firing y se recuperó (no es Grafana ni Kind) | PENDIENTE: disparo y recuperación en el Grafana del Kind |
| Cuello de botella corregido (antes/después) | Juan Ake / Eliam | — | — | — | PENDIENTE |
| Carga con dependencia caída y recuperación | Juan Ake / Emiliano | `carga/` (`PERFIL=continuo`) | — | validación del script 11-dic (no formal) | PENDIENTE; equivalencia "dependencia = MongoDB" a confirmar con el profesor |

## Evidencias del Word: qué falta capturar

| # | Captura | Quién | Cómo |
|---|---|---|---|
| 1 | Pipeline exitoso con todos los pasos y publicación | Emiliano | GitHub Actions del push a `equipo_1_final` |
| 2 | Pipeline fallido que no publica | Emiliano | `docs/calidad_cicd.md` (procedimiento de corrida fallida) |
| 3 | Integración exitosa simulador → Auditorías (201) | Kevin | `python -m simuladores.escenarios normal` en Kind |
| 4 | Error controlado con dependencia caída (simulador con Auditorías a 0; API con Mongo a 0) | Kevin / Juan Felipe | escenarios `caida`; `probar_alerta_slo.sh` |
| 5 | Pods, probes, recursos (y HPA) | Juan Ake | `kubectl get pods,deploy,hpa`, `kubectl describe deploy audits-api` |
| 6 | Dashboard con negocio, dependencias y SLO **durante la carga** | Juan Felipe | Grafana `audits-api` en la ventana de la corrida formal |
| 7 | Loki con dos servicios y el mismo request_id | Juan Felipe / Kevin | `rastrear_request_id.sh` + Explore con `consulta_logql.txt` |
| 8 | Resultado de k6 y reporte de SLO | Juan Ake / Emiliano | `resumen.md` de la corrida + `consultar_slo.sh` |
| 9 | Alerta en firing y recuperada (extra) | Juan Felipe / Juan Ake | `probar_alerta_slo.sh` + Alerting → historial |
| 10 | Estructura de archivos | cualquiera | `tree -L 2 backend/audits` |

No afirmar "100 % cumplido" mientras haya filas PENDIENTE: faltan ejecuciones en Actions y en el
Kind del equipo, la aceptación de equivalencias para Auditorías (simuladores, exención, dependencia
= MongoDB) y la integración/token del proveedor real.

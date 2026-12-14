# Calidad, CI/CD y carga — Auditorías

Responsable: Emiliano (parte 3). Rama: `equipo_1_final`.
Workflow: [`.github/workflows/cicd_equipo_1_audits.yaml`](../../../.github/workflows/cicd_equipo_1_audits.yaml).
Carga: [`carga/README.md`](../carga/README.md).

Este documento describe lo que existe y lo que se verificó, con el identificador del run de
GitHub Actions o la carpeta de evidencia de cada afirmación. Revisión: 13-dic-2026.

## 1. Pipeline

Se dispara en cada `push` a `equipo_1_final` que toque `backend/audits/**` (app, tests,
`contrato/`, `k8s/`, `carga/`, `ci/`, Dockerfile, lock), `kubernetes/audits/**` (manifiestos
actuales que el humo despliega) o el propio workflow. También se puede lanzar a mano
(`workflow_dispatch`). Solo se publica desde `equipo_1_final`; nunca desde `main`.

```text
verificar (ubuntu-24.04, contents: read)
  checkout -> Python 3.14 + Poetry 2.4.1 (poetry check --lock, poetry sync)
  -> lint -> pytest + cobertura >= 70 % (Mongo de servicio, integración obligatoria)
  -> build linux/amd64 + linux/arm64 a un índice OCI local (sin push)
  -> separar plataformas y registrar digests (ci/artefacto.sh)
  -> Trivy por plataforma (reporte completo + puerta CRITICAL corregibles)
  -> humo Kind amd64 con la imagen candidata
humo-arm64 (ubuntu-24.04-arm, contents: read)       needs: verificar
  -> verifica sha256 del índice -> extrae arm64 -> humo Kind arm64
publicar (ubuntu-24.04, contents: read + packages: write)   needs: verificar, humo-arm64
  -> verifica que el índice descargado es el aprobado -> skopeo copy --all --preserve-digests
  -> comprueba que el digest remoto == digest aprobado -> manifiesto de despliegue + resumen
```

Cualquier paso fallido detiene los siguientes y `publicar` no corre. No hay
`continue-on-error`. Los tres jobs declaran `shell: bash`, que en Actions equivale a
`bash --noprofile --norc -eo pipefail`: sin `pipefail`, los pasos `pytest ... | tee` y
`trivy ... | tee` devolvían el estado de `tee` y **no bloqueaban** (hallazgo del run
49187838451, corregido en `9d39bfc` y demostrado con el run fallido 49189449029, sección 6).
Las actions están fijadas por SHA de commit; Trivy, k6 y Kind se
descargan con checksum fijado en el workflow. `packages: write` solo existe en el job que
publica, que no ejecuta código del proyecto salvo `ci/render.sh`/`ci/artefacto.sh`.
El token es el `GITHUB_TOKEN` efímero de Actions; no hay secretos en el repositorio.

### Lint (reproducible)

| Verificación | Herramienta |
|---|---|
| Python `app/` y `tests/` | `ruff` (dependencia dev en Poetry, reglas fijadas en `pyproject.toml`: E4, E7, E9, F, B) |
| Scripts Bash | `bash -n` + `shellcheck -S warning` |
| JSON de SLO/credenciales de ejemplo | `jq empty` |
| Script k6 en cada perfil | `k6 inspect` |
| Manifiestos | render de `deploy` y `smoke` con `kubectl kustomize` |

Única excepción de lint: `E402` en `app/main.py`, porque configura los logs JSON antes
de importar el resto a propósito (documentado en el propio archivo).

## 2. Pruebas

Autores: pruebas de dominio/persistencia de Eliam (`test_api.py`, `test_repository.py`,
`test_database.py`, `test_mongo_integration.py`); consolidación CI de Emiliano
(`test_calidad_cicd.py`, `test_disponibilidad.py`); contrato, autenticación, correlación y
simuladores de Kevin (`test_contrato.py`, `test_autenticacion.py`, `test_correlacion.py`,
`test_simuladores.py`); observabilidad de Juan Felipe (`test_observabilidad.py`); despliegue
de Juan Ake (`test_despliegue.py`). Todas corren en el mismo paso bloqueante del pipeline.

- **Unitarias** (sin red): `poetry run pytest -m 'not integration'`. Mocks del repositorio/colección.
- **Integración** (`@pytest.mark.integration`): MongoDB real y aislado (`MONGO_TEST_URI`).
  Cada sesión crea una base `audits_test_<uuid>` y la elimina al final; nunca usa la base
  de la URI ni la del proyecto. En CI `AUDITS_REQUIRE_INTEGRATION=1` convierte la ausencia
  de Mongo en falla (no se omiten en silencio).
- **Cobertura**: solo `app/` (`[tool.coverage.run] source`), sin exclusiones del dominio;
  `fail_under = 70` en `pyproject.toml` y `--cov-fail-under` en CI.

### Matriz requisito -> prueba

| Requisito | Pruebas |
|---|---|
| Creación de los tres orígenes | `test_tres_origenes_registran_evento_201`, `test_modelo_acepta_nueve_eventos`, `test_crea_nueve_acciones_y_consulta` (int.) |
| Consulta, filtros y paginación | `test_filtros_se_envian_a_repository`, `test_listado_paginado_respeta_limit_offset_y_total`, `test_consulta_individual_devuelve_evento`, `test_filtro_orden_limite_se_ejecutan_en_mongo`, `test_filtros_paginacion_y_empate_estable` (int.) |
| 404 | `test_no_encontrado_y_id_invalido` |
| 422 | `test_entrada_invalida_no_llega_a_mongo`, `test_campos_obligatorios`, `test_paginacion_y_filtros_invalidos`, `test_limite_de_profundidad` |
| Dependencia caída (mock) | `test_mongo_caido_log_json_y_metricas` (POST), `test_mongo_caido_en_consultas_503_sin_filtrar_credenciales` (GET lista e individual; log JSON con traceback y sin credenciales) |
| Mongo caído sin colgar la API | `test_disponibilidad.py` (6): tras una falla de conectividad las siguientes peticiones responden 503 sin tocar Mongo, con log ERROR y métrica; se reabre al vencer `MONGO_CORTE_S`; `/health` no depende del corte |
| Duplicados / conflictos | `test_reintento_devuelve_200_con_registro_original`, `test_conflicto_controlado`, `test_conflicto_compara_todos_los_campos`, `test_reintento_identico_y_conflictos`, `test_concurrencia_real_entre_repositorios`, `test_concurrencia_http` (int.) |
| Contrato | `test_contrato_openapi_expone_operaciones_y_respuestas` y `test_contrato.py::test_yaml_identico_a_la_api` (`contrato/openapi.yaml` == `app.openapi()`) |
| Autenticación / autorización | `test_autenticacion_falla_cerrado`, `test_sin_permiso_get`, `test_sin_permiso_post`, `test_no_suplanta_actor_ni_modulo`, `test_historicos_con_permisos_y_actor` (int.) |
| request_id concurrente | `test_request_id_concurrente_no_se_mezcla` (24 peticiones en 8 hilos) y `test_correlacion.py`. El `xfail` estricto original se retiró cuando Kevin implementó el middleware (`app/correlacion.py`). |

Resultados verificados:

| Dónde | Resultado |
|---|---|
| GitHub Actions, run 49188826105 (commit `f97fa36`, Mongo de servicio, integración obligatoria) | **199 passed**, cobertura de `app/` **95.50 %** |
| Local 13-dic-2026 (macOS arm64, Python 3.14), solo unitarias, commit `ef2fa0c` | 184 passed, cobertura 89.31 % |

## 3. Imagen, Trivy y trazabilidad del artefacto

1. Buildx construye `linux/amd64` y `linux/arm64` en **un índice OCI local** (`audits-oci.tar`),
   etiquetado `ghcr.io/<repo>-audits:<SHA completo>`. No hay push en esta etapa.
   `provenance`/`sbom` desactivados para que el índice contenga solo las dos imágenes.
2. `ci/artefacto.sh separar` lee el índice por contenido (cada blob se verifica contra su
   sha256), extrae cada plataforma a `docker-archive` y comprueba que la copia tiene la
   **misma config (image ID)** que el índice. Resultado: `artefacto.json`.
3. Trivy escanea cada `docker-archive` y CI comprueba que el `ImageID` reportado es el de
   `artefacto.json` para esa plataforma. Se guardan `trivy-<arch>.json/.txt` (todas las
   severidades) y `trivy-puerta-<arch>.txt`.
4. Puerta: `--severity CRITICAL --ignore-unfixed --exit-code 1` en **ambas** plataformas.
   No hay `.trivyignore` ni exclusiones. Si alguna vez hiciera falta una excepción, debe ser
   por CVE concreto, con justificación y fecha de revisión, y no se presentará como requisito cumplido.
5. Humo: amd64 en `verificar`, arm64 en un runner arm64 nativo. Ninguna plataforma se
   acredita con el escaneo o el humo de otra.
6. `publicar` verifica el sha256 del `.tar` y el digest del índice, publica con
   `skopeo copy --all --preserve-digests` (sin reconstruir) y comprueba que el digest
   remoto es el aprobado. Si la etiqueta del SHA ya existe con otro contenido, falla: una
   etiqueta por SHA no se sobrescribe; una corrección es un commit nuevo con su propio SHA.

Estado de Trivy 0.77.0 en GitHub Actions (run 49188826105, ambas plataformas): **0 CRITICAL**
corregibles, la puerta pasa; el reporte completo (todas las severidades, incluidas las no
corregibles) da `HIGH=51 MEDIUM=62 LOW=71 UNKNOWN=16` por plataforma. Hay HIGH con corrección disponible que no bloquean según la
regla pero conviene atender (propuesta para Eliam, vía `poetry update`, no a mano):
`pymongo 4.18.2 -> 4.18.3` (CVE-2026-106435), `dnspython 2.8.0 -> 2.9.2`
(CVE-2026-114605, CVE-2026-128089), `setuptools` de la imagen base. Control negativo:
la misma puerta sobre `python:3.9.0-slim` devolvió exit 1 (24 CRITICAL corregibles).

## 4. SHA, publicación y despliegue

| Elemento | Valor |
|---|---|
| Etiqueta | `ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits:<SHA de 40 caracteres>` |
| Prohibido | `latest`, `<rama>-latest`, número de run |
| Prueba de identidad | digest del índice en `despliegue.json` y en el resumen del run |
| Revisión dentro de la imagen | label `org.opencontainers.image.revision=<SHA>` |

Relación commit → imagen → despliegue: el run de Actions del commit `X` publica
`...-audits:X`, deja el artefacto `audits-despliegue-X` con `despliegue.json`
(commit, imagen, digest, URL del run) y `audits-deploy-X.yaml`, y escribe la misma tabla
en el resumen del run. Para desplegar (Juan Ake):

```bash
SHA=<sha publicado>
bash backend/audits/ci/render.sh --sha "$SHA" > /tmp/audits-$SHA.yaml   # falla si no es un SHA de 40 hex
kubectl apply -f /tmp/audits-$SHA.yaml
kubectl -n proyecto-final get deploy audits-api -o jsonpath='{.spec.template.spec.containers[0].image}'
```

`render.sh` aplica una sola transformación (`images:` de kustomize) sobre la base y
verifica que ninguna imagen de Auditorías quede sin el SHA. Base: `backend/audits/k8s/`
(manifiestos de Juan Ake, única fuente para CI, humo y despliegue; no hay copia en `ci/`).
`k8s/api.yaml` fija además la etiqueta del último SHA publicado y verificado, nunca `latest`.

## 5. Humo en Kind efímero (extra)

`ci/smoke_kind.sh` (mismo script en CI y en cualquier máquina con Docker+Kind+kubectl):

1. Crea un cluster con nombre único y usa solo el contexto `kind-<nombre>`; si el nombre
   existe, aborta sin tocarlo. Nodo fijado por digest.
2. Carga la imagen candidata (archivo de CI) con `kind load image-archive`; el Deployment
   usa `imagePullPolicy: Never`, así que es imposible que use la imagen de GHCR.
3. Renderiza **los manifiestos reales del módulo** (`render.sh --perfil smoke`): mismos
   Deployment/Service/ConfigMap y probes, más un Mongo `emptyDir` solo de humo y namespace aislado.
   El Secret de la base se elimina y se crean Secrets con contraseña aleatoria (`openssl rand`),
   que solo existen en ese cluster y se enmascaran en Actions.
4. Espera readiness con timeout (`rollout status --timeout`) y comprueba que los pods usan la imagen candidata.
5. Descarta un `/health` falso positivo: ejecuta `python -m app.schema` dentro del pod
   (conexión autenticada a Mongo con el Secret, crea colección e índices) y verifica los
   índices desde Mongo.
6. HTTP por el Service: `/health` 200; `GET /auditorias` sin credenciales 401; token
   inventado no autoriza; `POST` sin credenciales no persiste nada; `/openapi.json` y `/metrics`.
7. Siempre recoge recursos, eventos, `describe`, logs de API/Mongo y elimina el cluster.

Mejora posible (no exigida): añadir al humo un `POST` autenticado → 201 con el emisor de
prueba de Kevin. Hoy el flujo autenticado completo se prueba en el ensayo de integración en
Kind (`k8s/ensayo_integracion.sh`, 32/32 pasos).

Verificado localmente (Kind v0.32 cliente, nodo v1.36.4, arm64): humo OK con la imagen del
árbol de trabajo y con el `docker-archive` extraído del índice OCI. Prueba negativa: una
imagen con `MONGO_TIMEOUT_MS=0` pasó readiness (el `/health` habría sido falso positivo) y
el humo **falló** en el paso 5; el cluster se limpió y el cluster ajeno `web3` no se tocó.

## 6. Evidencia de ejecuciones en GitHub Actions

| Evidencia | Run | Resultado |
|---|---|---|
| Corrida exitosa con el cortocircuito de MongoDB (push a `equipo_1_final`, commit `86cd0f4`; imagen en `k8s/api.yaml`) | [49199634722](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49199634722) | 205 pruebas, cobertura 95.57 %; puerta Trivy CRITICAL en verde; humo amd64 y arm64 OK; publicada `...-audits:86cd0f4c97ccd8c8d8aaf2e5ae5c966d5f6092ea`, índice `sha256:e4eb0f1904ec6beb5091063e14a8ad511c5661011b90ccaefc91dd282c267baa` |
| Corrida exitosa que publica (push a `equipo_1_final`, commit `f97fa36`) | [49188826105](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49188826105) | lint OK; 199 pruebas, cobertura 95.50 %; Trivy 0 CRITICAL; humo amd64 y arm64 OK; publicada `...-audits:f97fa362eb6d0ce0f7740f8bf781e4f998aa15d8`, índice `sha256:bb3361694869f5ad74a8a4213e0165622cd015ab49507f5caa50b17b5932a4a5` |
| Corrida fallida que no publica (mismo commit, `cobertura_minima=100`) | [49189449029](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49189449029) | "Coverage failure: total of 95 is less than fail-under=100"; `humo-arm64` y `publicar` **skipped** |
| Hallazgo: puerta que no bloqueaba (antes de `9d39bfc`) | [49187838451](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49187838451) | con `cobertura_minima=100` pytest falló pero el paso quedó en verde por `| tee` sin `pipefail`; la publicación se detuvo solo porque la etiqueta del SHA ya existía con otro digest |
| Ejecuciones anteriores con este workflow | 48922405093, 49046310227 | exitosas; esta última publicó `6e6720b` |

Capturas: resumen del run, job `verificar` con todos los pasos, job `publicar`, extracto del
log (lint, cobertura, Trivy, humo, digest remoto) y la corrida fallida, en el documento de
entrega del equipo.

### Repetir la corrida fallida controlada (sin tocar código ni la rama)

1. Actions → "Auditorías (equipo 1) - CI/CD" → *Run workflow* en `equipo_1_final` con
   `cobertura_minima = 100` (o `trivy_severidad = CRITICAL,HIGH`, que bloquea los HIGH corregibles).
2. Esperado: `verificar` falla en "Pytest" (o en "Trivy - puerta"); `humo-arm64` y `publicar` quedan *skipped*.
3. Nada que revertir: los parámetros solo existen en esa ejecución y solo endurecen puertas.

## 7. Checklist para reproducir en cada máquina

Requisitos: Git, Python 3.14, Poetry 2.4.x, Docker, Kind, kubectl (jq/skopeo solo para `artefacto.sh`).

```bash
cd backend/audits
poetry sync --no-root                                   # 1. dependencias exactas del lock
poetry run ruff check app tests                         # 2. lint
poetry run pytest -m 'not integration' --cov            # 3. unitarias + cobertura
bash scripts/probar_api_mongo.sh                        # 4. suite completa con Mongo desechable
docker build -t audits-local:$(git rev-parse HEAD) .    # 5. imagen local
IMAGE_REF=audits-local:$(git rev-parse HEAD) bash ci/smoke_kind.sh   # 6. humo Kind efímero
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.77.0 \
  image --severity CRITICAL --ignore-unfixed --exit-code 1 audits-local:$(git rev-parse HEAD)  # 7. Trivy
bash ci/render.sh --sha <sha publicado> | less          # 8. manifiesto del SHA publicado
```

Sin `skopeo` instalado: `SKOPEO="docker run --rm -i -v $PWD:$PWD quay.io/skopeo/stable:v1.21.0" bash ci/artefacto.sh ...`.
Ninguno de estos pasos usa la base de datos ni el cluster del proyecto.

## 8. Estado de la parte de CI/CD y carga

| Tema | Estado |
|---|---|
| Workflow con Poetry → lint → pytest+cobertura → build → Trivy → humo → GHCR | DEMOSTRADO (run 49188826105) |
| Falla bloquea la publicación | DEMOSTRADO (run 49189449029) |
| Etiqueta por SHA, Deployment sin `latest` | DEMOSTRADO (`k8s/api.yaml` y `ci/render.sh`) |
| Humo en Kind efímero (extra) | DEMOSTRADO en amd64 y arm64 dentro del run |
| SLOs acordados antes de la medición formal | `carga/slo/slos-v1.json`, estado `acordado` (commit `f97fa36`) |
| Carga formal, estrés, cuello de botella y dependencia caída | ver [reporte de rendimiento](reporte_rendimiento.md) |

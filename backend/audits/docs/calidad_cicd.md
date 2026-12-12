# Calidad, CI/CD y carga — Auditorías

Responsable: Emiliano (parte 3). Rama: `equipo_1_final`.
Workflow: [`.github/workflows/cicd_equipo_1_audits.yaml`](../../../.github/workflows/cicd_equipo_1_audits.yaml).
Carga: [`carga/README.md`](../carga/README.md).

Este documento describe lo que existe y lo que se verificó. Lo que no se ha ejecutado
en GitHub Actions o en el Kind del equipo está marcado **PENDIENTE**.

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
`continue-on-error`. Las actions están fijadas por SHA de commit; Trivy, k6 y Kind se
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
(`test_calidad_cicd.py`). Las pruebas de contrato YAML, verificador de tokens y
simuladores de Kevin se agregarán a esta misma suite cuando existan.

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
| Duplicados / conflictos | `test_reintento_devuelve_200_con_registro_original`, `test_conflicto_controlado`, `test_conflicto_compara_todos_los_campos`, `test_reintento_identico_y_conflictos`, `test_concurrencia_real_entre_repositorios`, `test_concurrencia_http` (int.) |
| Contrato | `test_contrato_openapi_expone_operaciones_y_respuestas` (OpenAPI generado por la app). **PENDIENTE (Kevin)**: equivalencia con `contrato/openapi.yaml` |
| Autenticación / autorización | `test_autenticacion_falla_cerrado`, `test_sin_permiso_get`, `test_sin_permiso_post`, `test_no_suplanta_actor_ni_modulo`, `test_historicos_con_permisos_y_actor` (int.) |
| request_id concurrente | `test_request_id_concurrente_no_se_mezcla`: **PENDIENTE**, marcada `xfail(strict=True)` porque el middleware `X-Request-Id` no existe aún. Cuando Kevin/Juan Felipe lo implementen, la prueba pasa, `strict` hace fallar la suite y obliga a quitar el `xfail` en el mismo commit. No se cuenta como prueba aprobada. |

Resultado local verificado (11-dic-2026, macOS arm64, Python 3.14.7, Mongo 7.0 en contenedor):
`87 passed, 1 xfailed`, cobertura de `app/` **92.64 %** (solo unitarias: 79.56 %).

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

Estado de Trivy 0.77.0 sobre la imagen actual (local, 11-dic-2026): **0 CRITICAL** en
amd64 y arm64; la puerta pasa. Hay HIGH con corrección disponible que no bloquean según la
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
verifica que ninguna imagen de Auditorías quede sin el SHA. Base actual:
`kubernetes/audits/backend_deployment.yaml`. **Cuando Juan Ake cree `backend/audits/k8s/`**
(con `kustomization.yaml`), se cambia una línea (`AUDITS_K8S_BASE` por defecto en
`ci/render.sh`) y CI/humo/despliegue usan esa única fuente; no hay copia de manifiestos en `ci/`.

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

**PENDIENTE (Kevin)**: cuando exista el verificador y un emisor de prueba, añadir al humo
`POST` autenticado → 201 y `GET /auditorias/{id}` → 200 (marcado en el script).

Verificado localmente (Kind v0.32 cliente, nodo v1.36.4, arm64): humo OK con la imagen del
árbol de trabajo y con el `docker-archive` extraído del índice OCI. Prueba negativa: una
imagen con `MONGO_TIMEOUT_MS=0` pasó readiness (el `/health` habría sido falso positivo) y
el humo **falló** en el paso 5; el cluster se limpió y el cluster ajeno `web3` no se tocó.

## 6. Evidencia de ejecuciones en GitHub Actions

| Evidencia | Estado |
|---|---|
| Run exitoso que publica `...-audits:<SHA>` | **PENDIENTE**: requiere push a `equipo_1_final` autorizado |
| Run fallido que no publica | **PENDIENTE**: procedimiento abajo |
| Reportes Trivy/cobertura del run | **PENDIENTE**: artefactos `audits-evidencias-*` del run |

Verificado solo en local (no sustituye a Actions): lint, pytest+cobertura, build
multi-arquitectura OCI, separación con verificación de digests, Trivy por plataforma con
ImageID coincidente, humo Kind, publicación en un registro local desechable con
`--preserve-digests` y digest remoto == aprobado, `actionlint` del workflow sin hallazgos.

### Procedimiento: corrida exitosa

1. Push autorizado de estos cambios a `equipo_1_final`.
2. Actions → "Auditorías (equipo 1) - CI/CD" → run del commit. Esperar `verificar`, `humo-arm64`, `publicar` en verde.
3. Capturar: resumen del run (tabla de imagen/digest), job `publicar`, artefactos.
4. Confirmar en GHCR: `docker buildx imagetools inspect ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits:<SHA>`
   muestra el digest de `despliegue.json` y las dos plataformas.

### Procedimiento: corrida fallida controlada (sin tocar código ni la rama)

Hacerla **antes** de la exitosa sobre un commit aún no publicado, o sobre un commit nuevo,
para poder demostrar que su etiqueta no existe en GHCR.

1. Actions → "Auditorías (equipo 1) - CI/CD" → *Run workflow* en `equipo_1_final` con
   `trivy_severidad = CRITICAL,HIGH` (bloquea los HIGH corregibles reales de la sección 3)
   o `cobertura_minima = 99` (cobertura real 92.64 %).
2. Esperado: `verificar` falla en "Trivy - puerta" o en "Pytest"; `humo-arm64` y `publicar` quedan *skipped*.
3. Evidencia: captura del run y `docker buildx imagetools inspect ...:<SHA>` → *not found*
   (si ese SHA no se publicó antes).
4. Nada que revertir: los parámetros solo existen en esa ejecución y solo endurecen puertas.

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

## 8. Entregas y pendientes por persona

| Para | Qué | Estado |
|---|---|---|
| Juan Ake | SHA exacto: resumen del run / `despliegue.json`; desplegar con `ci/render.sh --sha` | PENDIENTE de primer run |
| Juan Ake | La base actual usa `main-latest`, `imagePullPolicy: Always`, un Secret con credenciales en texto en Git y no tiene `resources`. Al mover a `backend/audits/k8s/` conservar: nombre de imagen, `app: audits-api`, contenedor `audits-api` en índice 0, Service `audits-service:8001`, ConfigMap `audits-config` (`MONGO_DB`, `MONGO_COLLECTION`), Secret `audits-database-secret` (`MONGO_URI`) | Coordinar |
| Juan Ake / Juan Felipe | Revisar y firmar `carga/slo/slos-v1.json` antes de la medición formal | PENDIENTE |
| Kevin | Verificador de tokens → humo con POST autenticado; middleware `X-Request-Id` → quitar `xfail`; `contrato/openapi.yaml` + prueba de equivalencia; tokens de prueba por emisor para `carga/credenciales.json` | PENDIENTE |
| Eliam | Actualizar `pymongo`/`dnspython` por HIGH corregibles; revisar la observación de recuperación tras pausa de Mongo (`WaitQueueTimeoutError`, ver `carga/README.md`) | Propuesta |
| Juan Felipe | Las métricas k6 son latencia de cliente; comparar con el histograma del servidor en Grafana | Coordinar |

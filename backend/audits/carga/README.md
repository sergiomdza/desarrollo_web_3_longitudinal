# Pruebas de carga de Auditorías (k6)

Preparó: Emiliano. Mediciones: Juan Ake (exploratoria) y Emiliano (formal). Métricas/paneles: Juan Felipe.
Este archivo explica cómo correr las pruebas; los resultados están en
[docs/reporte_rendimiento.md](../docs/reporte_rendimiento.md).

## Por qué k6

Modelo de llegada abierto (`ramping-arrival-rate`: la tasa no baja cuando el servicio se
vuelve lento, así no se oculta la saturación), umbrales que hacen fallar la corrida (exit 99),
métricas propias para clasificar errores, exportación cruda (`--out csv`) y un binario o
imagen Docker sin dependencias de Python que pueda correr dentro del cluster.

## 1. Qué genera

| Escenario | Origen representado | Operación |
|---|---|---|
| `emisor_usuarios` | Usuarios y Autenticación | `POST /auditorias` crear / eliminar / cambiar_rol |
| `emisor_productos` | Categorías/Productos | `POST /auditorias` crear / modificar / eliminar |
| `emisor_prestamos` | Préstamos | `POST /auditorias` solicitar / aprobar / devolver |
| `lectores` | Consulta de auditoría | `GET /auditorias` filtrada (módulo, acción, actor; limit 10/20/50), paginada profunda, `GET /auditorias/{id}` de IDs existentes |

- Cada evento nuevo tiene `id_evento` (UUID) y `fecha` nuevos; recursos, detalles,
  zonas horarias (UTC y -06:00) y tamaños variados. Sin datos personales.
- Un **reintento** (sin respuesta, 502/503/504; hasta `MAX_REINTENTOS` con espera creciente)
  reenvía **el mismo cuerpo**: mismo UUID y fecha. Si el primer intento sí se guardó, el
  reintento recibe 200 y se cuenta en `reintentos_deduplicados_200`.
- `setup()` antes de medir: `/health`; compara campos y enums del generador con el
  `/openapi.json` publicado por la API (aborta si el contrato cambió); prueba cada credencial
  (un `POST` por emisor → 201, un `GET` por lector → 200) y **aborta** si alguna es rechazada:
  un 401/403/422 por fixture mal hecho no se mide como capacidad. Reúne IDs existentes para las lecturas.
- No se carga `/health` ni `/metrics`.

**Tipo de evidencia**: carga directa k6 → Auditorías que *representa* tres orígenes con
tres credenciales. No es la prueba de integración por emisores HTTP (simuladores de Kevin);
cada resumen lo indica.

## 2. Clasificación de errores

| Métrica | Fórmula / contenido |
|---|---|
| `tasa_5xx` | respuestas 5xx / respuestas HTTP recibidas (explícita; no incluye fallas de transporte) |
| `tasa_errores_transporte` | peticiones sin respuesta HTTP (timeout, conexión rechazada, DNS) / peticiones |
| `errores_fixture` | 401, 403, 422 → la corrida es inválida (umbral `count==0`, aborta) |
| `errores_negocio` | 404 de un ID existente, 200/409 para un evento nuevo, página con elementos que no cumplen el filtro |
| `errores_4xx_otros` | cualquier otro 4xx |
| `eventos_sin_confirmar` | eventos que agotaron reintentos sin 201/200 |
| `http_req_duration` | latencia de cliente, etiquetada `fase`, `tipo` (escritura/lectura), `origen`, `name`, `escalon` |

## 3. SLO (acordados ANTES de medir)

Especificación versionada: [`slo/slos-v1.json`](slo/slos-v1.json), estado **acordado** el
13-dic-2026 (Emiliano, Juan Ake, Juan Felipe) sin cambiar las cifras propuestas el 12-dic.
El script lee de ahí umbrales y condiciones; no hay cifras duplicadas en el código.

| SLO | Umbral | Condiciones |
|---|---|---|
| SLO-1 latencia | p95 < 300 ms en fase sostenida, endpoints de negocio | 40 rps, 1 m calentamiento + 2 m rampa + 10 m sostenida, mezcla 60 % escritura (20/20/20) / 40 % lectura, ≥ 20 000 documentos previos, Kind del equipo, k6 en el cluster |
| SLO-2 errores | tasa_5xx < 1 % en fase sostenida | mismas |

Validez de la corrida (no son SLO): `errores_fixture == 0`, `errores_negocio == 0`, transporte < 1 %.

Por qué estos valores: Auditoría está en el camino de escritura de tres módulos, así que una
latencia alta se suma a la de cada operación de negocio; 300 ms de p95 deja margen dentro de un
presupuesto típico de 1 s por operación del usuario. 40 rps es varias veces el tráfico esperado
de un grupo escolar con tres emisores y deja ver la cola de latencia. Un 1 % de 5xx equivale a
perder como máximo 1 de cada 100 eventos sin reintento: con los reintentos idempotentes de los
emisores no se pierde ninguno. Cambiar cifras después de medir requiere `slos-v2.json` y una
medición nueva.
El perfil `base` se niega a correr con un SLO no acordado salvo `PERMITIR_SLO_PROPUESTO=1`,
y el resumen marca la corrida como **NO formal** si el SLO no está acordado o si se
cambió alguna condición por variable de entorno.

## 4. Perfiles

| `PERFIL` | Uso | Ejecutor | Umbrales |
|---|---|---|---|
| `humo` | validar credenciales y script (~30 s, 2 rps) | rampa corta | solo validez |
| `semilla` | crear volumen de datos (`SEMILLA_TOTAL`, `SEMILLA_VUS`) | iteraciones compartidas | fixture, sin confirmar |
| `base` | **medición formal del SLO**: calentamiento → rampa → sostenida | `ramping-arrival-rate` | SLO-1/2 sobre `fase:sostenida` + validez |
| `estres` | aumento progresivo hasta incumplir: `TASA_INICIAL`, `PASO`, `TASA_MAXIMA`, `RAMPA_ESCALON`, `ESCALON` | escalones | SLO por escalón; corte si 5xx o transporte > 50 % |
| `continuo` | tráfico estable para borrar un pod, rollout, Mongo caído: `TASA_CONTINUA`, `DURACION` | constante | SLO + `eventos_sin_confirmar == 0` |

Otras variables: `BASE_URL`, `TASA`, `CALENTAMIENTO`, `RAMPA`, `SOSTENIDA`, `MEZCLA`
(`usuarios=0.2,productos=0.2,prestamos=0.2,lectura=0.4`, debe incluir los tres orígenes),
`MEZCLA_LECTURA`, `VUS_MAX`, `MAX_REINTENTOS`, `TIMEOUT_PETICION`, `SEMILLAS_SETUP`, `IDS_EXISTENTES`.

## 5. Ejecutar

Credenciales: copiar `credenciales.example.json` a `credenciales.json` (ignorado por Git)
con tokens de **prueba** emitidos por el verificador acordado con Kevin. Cada token debe
corresponder a su `actor_id` y módulo (la API rechaza lo contrario). En el Kind de pruebas,
`backend/audits/k8s/demo.sh` genera el par de claves y `credenciales.json` en
`$AUDITS_STATE_DIR/secretos/` (fuera de Git): usar `CREDENCIALES_FILE=$AUDITS_STATE_DIR/secretos/credenciales.json`.

```bash
# Desde la raíz del repo. MODO=cluster ejecuta k6 en un pod (no mide el port-forward).
export CREDENCIALES_FILE=backend/audits/carga/credenciales.json

MODO=cluster PERFIL=humo bash backend/audits/carga/run_k6.sh
MODO=cluster PERFIL=semilla SEMILLA_TOTAL=20000 bash backend/audits/carga/run_k6.sh
MODO=cluster PERFIL=estres TASA_INICIAL=10 PASO=10 TASA_MAXIMA=200 bash backend/audits/carga/run_k6.sh
MODO=cluster PERFIL=base PERMITIR_SLO_PROPUESTO=1 bash backend/audits/carga/run_k6.sh   # exploratoria
MODO=cluster PERFIL=base bash backend/audits/carga/run_k6.sh                             # formal (SLO acordado)
MODO=cluster PERFIL=continuo DURACION=15m TASA_CONTINUA=20 bash backend/audits/carga/run_k6.sh

# Local (k6 instalado o imagen Docker), p. ej. contra un port-forward:
MODO=local BASE_URL=http://host.docker.internal:8001 PERFIL=humo bash backend/audits/carga/run_k6.sh
```

Variables de cluster: `KUBE_CONTEXT`, `AUDITS_NAMESPACE` (por defecto `proyecto-final`),
`K6_NAMESPACE`. El pod `k6-audits-*` pide 500m CPU / 256Mi y se elimina al terminar; en Kind
comparte el nodo con la API, lo que debe constar en el reporte.

Cada corrida deja `carga/resultados/<fecha>-<perfil>/` (ignorado por Git; copiar lo firmado a
`evidencias/`): `resumen.md`, `resumen.json`, `k6-summary.json`, `crudo.csv.gz` (cada
petición con etiquetas, para comparar corridas) y `entorno.txt` (host, CPUs/memoria de Docker,
nodos, imagen/réplicas/recursos de `audits-api`, HPA, `kubectl top`).

## 6. Escenarios de falla y recuperación (con `PERFIL=continuo` corriendo)

| Escenario | Acción (otra terminal) | Qué observar |
|---|---|---|
| Eliminar un pod de API | `kubectl -n proyecto-final delete pod -l app=audits-api --wait=false` (uno a la vez: `... delete pod <nombre>`) | `tasa_5xx`, transporte y `eventos_sin_confirmar` ≈ 0; datos conservados |
| Rollout | `bash backend/audits/ci/render.sh --sha <nuevo SHA> \| kubectl apply -f -` y `kubectl rollout status deploy/audits-api` | sin errores durante el rollout |
| Mongo caído y recuperación | `MONGO_STS=audits-mongo bash kubernetes/audits/observabilidad/probar_alerta_slo.sh --confirmar` (escala Mongo a 0 y lo restaura) | 503 inmediatos (cortocircuito), alerta SLO-2 en firing, recuperación |
| Auditorías caída vista por un emisor | con los simuladores de Kevin (otra evidencia) | error controlado del emisor |

Interpretación: el resumen dice si los umbrales cumplen; en `estres` muestra p95 y 5xx por
escalón, el último que cumple y el primero que incumple. El primer recurso saturado se
identifica con Grafana/`kubectl top` (CPU de pods API, pool/latencia de Mongo) en ese mismo
intervalo; k6 por sí solo no lo determina.

## 7. Validación del script (no es medición)

El 11-dic-2026 se validó el script en una Mac arm64 contra la API real con Mongo 7.0 en
contenedor y un **arnés de identidad de prueba que solo existió en una carpeta temporal**
(antes de que existiera el verificador de Kevin; no se versiona). Lo comprobado:

- `humo`: 88 peticiones de los 4 escenarios, 32 eventos 201, 0 errores de cualquier clase.
- Credencial inválida: `setup()` abortó (exit 108) sin medir.
- `continuo` 40 s pausando Mongo 8 s: 503 clasificados como `tasa_5xx`, 424 reintentos con el
  mismo cuerpo y 1 reintento deduplicado (200, mismo `id_evento`); umbrales en rojo (exit 99).
  Esta observación (503 y `WaitQueueTimeoutError` mientras los reintentos saturaban el pool)
  se confirmó en Kind el 13-dic como cuello de botella y se corrigió con el cortocircuito de
  `app/disponibilidad.py`: ver el antes y después en `docs/reporte_rendimiento.md`.
- `estres` corto (10/40/70 rps): tabla por escalón generada; sin incumplimiento en ese rango.
- `k6 inspect` válido en los cinco perfiles; `base` rechaza un SLO no acordado; una mezcla sin
  los tres orígenes se rechaza.

- `MODO=cluster` en un Kind efímero con la API desplegada por el humo: el pod k6 llegó al
  Service por DNS, pasó `/health` y la verificación de contrato, abortó en el preflight por el
  503 de autenticación aún no configurada en ese momento (exit 108), devolvió los archivos de resultados y se eliminó.

Ejecución contra Kind con tokens de prueba y resultados formales: [docs/reporte_rendimiento.md](../docs/reporte_rendimiento.md).

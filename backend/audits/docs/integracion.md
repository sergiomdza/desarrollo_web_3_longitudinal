# Integración, autenticación y simuladores

Responsable: Kevin. Esta guía es para los tres equipos que envían eventos a Auditorías
y para el resto del equipo 1 (cómo probarlo sin esos equipos).

## 1. Contrato

- Archivo versionado: [`contrato/openapi.yaml`](../contrato/openapi.yaml) (versión `2.0.0`).
- Se **genera desde la aplicación** (`app.openapi()`), así que describe exactamente lo
  que la API expone. Nunca se edita a mano:

  ```bash
  poetry run python -m contrato.sincronizar --escribir    # regenerar tras cambiar rutas/modelos
  poetry run python -m contrato.sincronizar --verificar   # falla si el YAML no coincide con el código
  poetry run python -m contrato.sincronizar --url http://localhost:8001   # contra una instancia corriendo
  ```

- `tests/test_contrato.py` falla en CI si el YAML y la API difieren, si los ejemplos no
  validan con los modelos o si falta seguridad/errores/`X-Request-Id` en las operaciones.
- Los ejemplos usan UUID `00000000-...` y fechas ilustrativas: no son eventos reales.

Los acuerdos de nombres, estados y paginación están en [acuerdos_contrato.md](acuerdos_contrato.md).

## 2. Guía para los equipos emisores

Un solo endpoint para todos: `POST /auditorias`. Que exista "auditoría de usuarios" no
significa que Auditorías cree o borre usuarios: Usuarios hace su operación y **después**
reporta el evento aquí.

| Módulo | Acciones | Cuándo emitir |
|---|---|---|
| `usuarios` | `crear`, `eliminar`, `cambiar_rol` | alta, baja y cambio de rol confirmados |
| `productos` | `crear`, `modificar`, `eliminar` | cambio del catálogo confirmado |
| `prestamos` | `solicitar`, `aprobar`, `devolver` | cambio de estado del préstamo confirmado |

Reglas:

1. **Emitir después de confirmar** el cambio en su base. Si el cambio falla, no se emite.
2. **Eliminar:** capturar el snapshot `antes` **antes** de borrar y enviarlo al confirmar.
3. **Actor ≠ dueño del recurso:** `actor_id` es quien ejecuta la operación (el encargado
   que aprueba), no el dueño (el solicitante va en `detalles.solicitante_id`).
4. **Préstamos con varios productos:** `detalles.productos_ids` como lista.
5. **Campos obligatorios:** `id_evento` (UUID generado una vez por operación), `modulo`,
   `accion`, `actor_id`, `recurso_id` (texto), `fecha` (ISO 8601 con zona) y `detalles`
   (objeto no vacío). Sin campos extra. No enviar contraseñas ni tokens en `detalles`.
6. **URL configurable** por ConfigMap con el DNS del Service:
   `http://audits-service.proyecto-final.svc.cluster.local:8001`. Nada de IPs/localhost.
7. **Timeout explícito** (sugerido: conexión 2 s, lectura 5 s).
8. **Reintentos:** solo ante timeout, error de red o 429/500/502/503/504, con un número
   limitado y espera creciente, reenviando **el mismo cuerpo** (mismo `id_evento` y `fecha`).
9. **Estados:** `201` registrado; `200` ya estaba registrado (reintento, tratar como éxito);
   `401/403` revisar credencial; `409` el `id_evento` se reutilizó con otros datos (bug del
   emisor); `422` cuerpo inválido; `503` Auditorías sin base o sin verificación configurada.
   `401/403/409/422` **no** se reintentan.
10. **Correlación:** propagar `X-Request-Id` de la petición original. Auditorías lo devuelve
    y lo registra como `request_id` en sus logs.

## 3. Autenticación

Auditorías valida el token **localmente** (sin llamar a Usuarios), así no depende de otro
servicio para funcionar.

| Variable | Uso |
|---|---|
| `AUDITS_JWT_ALGORITHM` | `RS256` (clave pública) o `HS256` (secreto compartido). Solo ese algoritmo se acepta. |
| `AUDITS_JWT_ISSUER` / `AUDITS_JWT_AUDIENCE` | Valores exactos de `iss` y `aud`. |
| `AUDITS_JWT_PUBLIC_KEY` o `AUDITS_JWT_PUBLIC_KEY_FILE` | PEM público (RS256). Una clave privada se rechaza. |
| `AUDITS_JWT_SECRET` | Solo HS256, ≥ 32 bytes, desde un Secret. |
| `AUDITS_JWT_LEEWAY_S`, `AUDITS_JWT_MAX_TTL_S` | Tolerancia de reloj (30 s) y vida máxima del token (24 h). |

Qué se verifica: firma, algoritmo, `iss`, `aud`, `exp`, `iat`, `sub`. Después:

- `sub` es el actor. El evento solo se acepta si `actor_id == sub`.
- `permisos` debe tener `AUDITORIAS:POST` para registrar y `AUDITORIAS:GET` para consultar
  (lista y detalle, como pide la imagen). `PUT`/`DELETE` solo para el CRUD histórico.
- `modulos` debe incluir el `modulo` del evento: un emisor no puede registrar a nombre de
  otro módulo.
- No hay delegación: un servicio no puede declarar otro actor. Lo que viene en el body o
  en headers como `X-Permissions` no da permisos. Solo se lee `Authorization: Bearer`.
- Sin configuración (o con configuración inválida) la API **falla cerrada**: `503` y un
  log ERROR al arrancar. No existe bypass ni token de ejemplo aceptado.

### Compatibilidad con Usuarios real (revisión de solo lectura)

Revisado en `backend/users/app/services/auth_service.py` y `routers/auth_routers.py`:

- Usuarios firma con PyJWT usando `SECRET_KEY` y `ALGORITHM` de su configuración
  (simétrico, tipo HS256) y entrega el token en la **cookie** `access_token`.
- Sus tokens solo traen `sub` (email) y `exp`. **No** traen `iss`, `aud`, `iat`,
  `permisos` ni `modulos`. Los roles existen (`Admin`, `Usuario`, `Mod`) pero no van en el token.

Por eso **hoy un token de Usuarios real no pasaría** la validación de Auditorías. Pendiente
de acordar con Usuarios (no inventado aquí):

1. Agregar `iss`, `aud: "auditorias"` e `iat` a sus tokens.
2. Agregar `permisos` (mapeo de rol a `AUDITORIAS:GET/POST`) y `modulos`.
3. Compartir el secreto por un Secret de Kubernetes (HS256, ya soportado) o pasar a RS256
   y publicar la clave pública.
4. Que los emisores envíen el token en `Authorization: Bearer`, no en cookie.

Mientras eso no exista, el extra de "token emitido por Usuarios" **no está acreditado**.

### Emisor de tokens de prueba

`simuladores/tokens.py` firma tokens RS256 con un par de claves generado en la máquina
de quien prueba, con `iss = urn:equipo1:simulacion:emisor-tokens-pruebas` y la marca
`simulacion: true`. **No es Usuarios** y no se despliega con la API.

```bash
poetry run python -m simuladores.tokens paquete --dir simuladores/.secretos
```

Genera en `simuladores/.secretos/` (ignorado por Git y por Docker): claves, tokens por
emisor, token lector, tokens negativos (expirado, firma ajena, audiencia/emisor
incorrectos, sin permiso), `credenciales.json` con el formato de `carga/` y `api.env`.

## 4. Correlación X-Request-Id

`app/correlacion.py` (middleware usado por la API y por los simuladores):

- Si llega un `X-Request-Id` válido (8–128 caracteres `[A-Za-z0-9._:-]`) se conserva; si
  falta o es inválido se genera un UUID4. Siempre se devuelve en la respuesta.
- Se guarda en un `ContextVar`, así que peticiones concurrentes no se mezclan (probado
  con 80 peticiones simultáneas, async y en hilos).
- Todos los logs de la petición llevan `request_id`, más una línea
  `Petición HTTP atendida` con método, ruta, estado y duración (no para `/health` ni `/metrics`).

Para Juan Felipe, en Loki:

```logql
{app=~"audits-api|simulador-.*"} | json | request_id="<id>"
```

## 5. Simuladores (herramienta de prueba)

Viven en `simuladores/`. Son **tres servicios separados** (misma imagen, distinto
`SIMULADOR_MODULO`) que hacen llamadas **HTTP reales** a `POST /auditorias`. No escriben en
MongoDB, no son los backends de los otros equipos y su estado es ficticio (en memoria,
marcado `simulacion: true`, también dentro de `detalles` del evento).

| Ruta del simulador | Qué hace |
|---|---|
| `POST /simulacion/operaciones` | Aplica una operación ficticia y emite su evento |
| `POST /simulacion/demo` | N operaciones variadas (datos deterministas por semilla) |
| `GET /simulacion/pendientes` | Eventos no entregados (en memoria, **no durables**) |
| `POST /simulacion/pendientes/reintentar` | Reentrega pendientes con el mismo cuerpo |
| `POST /simulacion/escenarios/reintento-identico` | Envía el mismo evento dos veces (201 y 200) |
| `POST /simulacion/escenarios/conflicto` | Mismo `id_evento` con otros datos (409, sin reintento) |

Reintentos: 1 intento + 3 reintentos (configurable hasta 5), espera 0.25 → 0.5 → 1 s con
tope de 2 s y jitter, usando `asyncio.sleep` (no bloquea). Solo ante timeout, red o
429/5xx. Si Auditorías no responde, el simulador devuelve un error JSON controlado
(`503` sin conexión, `504` timeout, `502` si Auditorías respondió 5xx o rechazó) con
`destino` y `causa`, y escribe un log ERROR con el traceback en el mismo registro.

Importante: el cambio de negocio ya se aplicó cuando falla la entrega. La respuesta lo
dice (`negocio.aplicado: true`, `auditoria.pendiente: true`). Ese pendiente vive en
memoria y **se pierde si el pod se reinicia**; un emisor real debería guardarlo en su
base (patrón outbox). Esto acredita el comportamiento de **los simuladores**, no que los
otros equipos ya lo implementen.

Diferencia entre fallas:

| Falla | Qué ve el emisor | Dónde se diagnostica |
|---|---|---|
| Auditorías caído (pods a 0) | 503/504 del simulador, log ERROR `Auditorías no disponible` en `simulador-*` | logs del simulador |
| MongoDB caído | Auditorías responde 503 `Error al comunicarse con la base de datos`; el simulador responde 502 | log ERROR `Error en la operación con MongoDB` en `audits-api` |

### Ejecutar en local (procesos separados)

Requiere Docker. Levanta Mongo desechable, la API y los tres simuladores en puertos
locales (configuración de prueba local) y corre todos los escenarios, incluidas las caídas:

```bash
poetry install --with simuladores
poetry run python -m simuladores.demo_local
```

### Ejecutar en Kind (Juan Ake)

Con `audits-api` ya desplegado en `proyecto-final`:

```bash
bash simuladores/k8s/desplegar.sh --cluster <nombre> --configurar-api-simulacion
kubectl -n proyecto-final port-forward svc/audits-service 8001:8001 &
kubectl -n proyecto-final port-forward svc/simulador-usuarios 8101:8080 &
kubectl -n proyecto-final port-forward svc/simulador-productos 8102:8080 &
kubectl -n proyecto-final port-forward svc/simulador-prestamos 8103:8080 &
export AUDITORIAS_URL=http://localhost:8001 SIM_USUARIOS_URL=http://localhost:8101 \
       SIM_PRODUCTOS_URL=http://localhost:8102 SIM_PRESTAMOS_URL=http://localhost:8103
poetry run python -m simuladores.escenarios normal
kubectl -n proyecto-final scale deploy/audits-api --replicas=0
poetry run python -m simuladores.escenarios caida
kubectl -n proyecto-final scale deploy/audits-api --replicas=2
poetry run python -m simuladores.escenarios recuperacion
```

Los simuladores llaman a Auditorías por DNS del Service (`simuladores-config`); los
port-forward solo los usa el runner desde la máquina. `--configurar-api-simulacion` monta
en la API la clave **pública del emisor de prueba** (`patch-api-auth-simulacion.yaml`): es
solo para el entorno aislado. En el despliegue normal, `audits-auth-config` debe tener los
datos de Usuarios real.

### Reemplazar simuladores por emisores reales

1. Cada equipo llama a `POST /auditorias` con el contrato y las reglas de la sección 2.
2. Configurar `audits-auth-config` con emisor/audiencia/clave de Usuarios real.
3. Borrar los simuladores: `kubectl -n proyecto-final delete -f simuladores/k8s/simuladores.yaml`
   (y los Secrets `simulador-*-tokens`).
4. Repetir la búsqueda por `request_id` en Loki con un servicio real.

## 6. Evidencia ejecutada

| Fecha | Entorno | Comando | Resultado |
|---|---|---|---|
| 2026-12-12 | Windows 11, Python 3.14.7, Poetry 2.4.1 | `poetry run pytest -m "not integration"` | 153 pasaron |
| 2026-12-12 | Igual + MongoDB 7.0 en Docker desechable | `AUDITS_REQUIRE_INTEGRATION=1 bash scripts/probar_api_mongo.sh` | 174 pasaron, cobertura 94.88 % |
| 2026-12-12 | Igual | `poetry run ruff check app tests simuladores contrato` | sin errores |
| 2026-12-12 | Igual | `poetry run python -m contrato.sincronizar --verificar` | contrato idéntico |
| 2026-12-12 | Procesos locales separados + Mongo Docker | `poetry run python -m simuladores.demo_local` | normal 32/32, caída 3/3, recuperación 9/9, Mongo caído OK |
| 2026-12-12 | Docker Desktop 29.8.1 | `docker build` de la API y de `simuladores/Dockerfile` | ambas construyen; la API no incluye httpx; la imagen de simuladores no contiene `.secretos` |

Resultados guardados (tipo de evidencia: **simulador → Auditorías**, tokens del emisor de
**prueba**) en [`evidencias/integracion_local_2026-12-12/`](../evidencias/integracion_local_2026-12-12/):
`normal.json`, `caida.json`, `recuperacion.json`, los logs de ambos servicios con el mismo
`request_id`, el log ERROR del simulador con Auditorías caído y el de MongoDB caído.

Observación: en Windows, conectar a un puerto local cerrado tarda hasta el timeout, por eso
la caída local salió como `504` (`ConnectTimeout`). En Kind con el Deployment en 0 réplicas
se espera `503` (conexión rechazada); ambos son errores controlados.

## 7. Pendientes

- **PENDIENTE (Kind):** ejecutar `desplegar.sh` y los escenarios en el cluster; capturas de
  Loki con el mismo `request_id` en `audits-api` y `simulador-*`. No se ejecutó en esta
  máquina (no tiene Kind instalado).
- **PENDIENTE (Usuarios real):** acordar claims/clave (sección 3). El token simulado no prueba
  compatibilidad con el servicio real.
- **PENDIENTE (Emiliano):** agregar `simuladores contrato` al `ruff check` del workflow y, si se
  quiere, `python -m contrato.sincronizar --url` en la prueba de humo.
- **PENDIENTE (Juan Ake):** agregar el `envFrom` de `audits-auth-config` al Deployment final.
- **PENDIENTE (profesor):** confirmar que los simuladores son aceptables como equivalencia de
  la integración con los otros equipos.

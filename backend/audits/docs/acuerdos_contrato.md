# Acuerdos del contrato (Kevin ↔ Eliam)

Registro de lo acordado entre el dueño del contrato (Kevin) y el dueño del modelo y la
persistencia (Eliam). El contrato publicado es `contrato/openapi.yaml`, generado desde el código.

## Acordado (versión 2.0.0)

| Tema | Acuerdo |
|---|---|
| Recepción | Un solo `POST /auditorias` para los tres módulos. |
| Campos | `id_evento` (UUID), `modulo`, `accion`, `actor_id`, `recurso_id`, `fecha` (con zona), `detalles` (objeto no vacío). Sin campos extra. La API agrega `id`, `registrada_en` y `version_esquema`. |
| Acciones | usuarios `crear/eliminar/cambiar_rol`; productos `crear/modificar/eliminar`; prestamos `solicitar/aprobar/devolver`. |
| Respuestas | 201 nuevo, 200 reintento idéntico, 401, 403, 404, 409, 422, 503. |
| Deduplicación | Única por `modulo + id_evento`, atómica en MongoDB (Eliam). |
| Consulta | `GET /auditorias` con `modulo`, `actor_id`, `accion`, `limit` (1–100), `offset`; respuesta `{items, total, limit, offset}`, orden `fecha desc, id desc`. `GET /auditorias/{id}` o 404. |
| Permisos | `AUDITORIAS:GET` para las dos consultas, `AUDITORIAS:POST` para registrar. Vienen del token verificado, nunca del body. |
| Identidad | `Principal` (Eliam) lo construye el verificador JWT (Kevin): `actor_id = sub`, `permisos`, `modulos`. |
| Correlación | `X-Request-Id` es de transporte; `id_evento` es de negocio. Son distintos. |

## Cambios de Kevin sobre archivos compartidos

Cambios pequeños, sin alterar el comportamiento de Eliam:

- `app/dependencies.py`: `get_principal` ahora llama al verificador (`app/autenticacion.py`)
  en lugar de responder siempre 503. Se mantiene la falla cerrada si no hay configuración.
  Solo se acepta `Authorization: Bearer` (antes también se miraba la cookie para elegir entre
  401 y 503).
- `app/main.py`: inicializa la verificación al arrancar, agrega el middleware de
  `X-Request-Id` y usa el OpenAPI enriquecido de `app/contrato.py`.
- `pyproject.toml` / `poetry.lock` (Poetry 2.4.1, solo altas): `pyjwt[crypto]` en main,
  `pyyaml` en dev y el grupo opcional `simuladores` con `httpx` (no entra en la imagen de la API).
- `tests/test_calidad_cicd.py`: se quitó el `xfail` estricto de la prueba de `X-Request-Id`
  porque ya pasa (Emiliano lo había dejado así a propósito).
- `.dockerignore`: excluye `simuladores/.secretos` y `simuladores/.ejecuciones`.

## Cómo cambiar el contrato

1. Cambiar modelos/rutas (Eliam) o documentación del contrato (`app/contrato.py`, Kevin).
2. Si cambia algo que un emisor ya usa, subir la versión (`app.version` en `main.py`):
   menor para agregados compatibles, mayor para cambios incompatibles.
3. `poetry run python -m contrato.sincronizar --escribir` y commitear el YAML junto con el código.

## Pendiente de acordar

- Claims de Usuarios real (`iss`, `aud`, `iat`, `permisos`, `modulos`) y forma de compartir
  la clave. Ver `docs/integracion.md`, sección 3.

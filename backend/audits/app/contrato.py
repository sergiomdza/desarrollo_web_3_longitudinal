"""Contrato OpenAPI publicado por la API (responsable: Kevin).

La fuente de verdad del contrato es la aplicación: rutas y modelos de Eliam más
la documentación de seguridad, correlación, errores y ejemplos que se agrega aquí.
``contrato/openapi.yaml`` es la exportación versionada de ``app.openapi()`` y
``tests/test_contrato.py`` falla si ambos difieren (ver contrato/sincronizar.py).

Los ejemplos usan UUID y fechas ilustrativos (prefijo 00000000-...); no son
eventos reales ni evidencia de ejecución.
"""

from copy import deepcopy

from fastapi.openapi.utils import get_openapi

from app.correlacion import ENCABEZADO, PATRON_REQUEST_ID

DESCRIPCION = """
Bitácora de acciones de la plataforma (equipo 1, Auditoría y Cumplimiento).

**Quién llama:** Usuarios y Autenticación, Categorías/Productos y Préstamos envían
eventos con `POST /auditorias` **después de confirmar** su cambio. Auditorías no
llama a otros servicios.

**Autenticación:** `Authorization: Bearer <JWT>`; firma, `iss`, `aud`, `exp` e `iat`
verificados localmente. El actor del evento es el `sub` del token; `permisos`
debe incluir `AUDITORIAS:POST` (escritura) o `AUDITORIAS:GET` (consulta) y
`modulos` debe incluir el módulo de origen del evento. Sin configuración de
verificación la API responde 503 (falla cerrada).

**Idempotencia:** `(modulo, id_evento)` es único. Reenviar el MISMO cuerpo devuelve
`200` con el registro original; reutilizar el `id_evento` con otros datos devuelve
`409`. El emisor conserva `id_evento` y `fecha` en cada reintento.

**Correlación:** `X-Request-Id` opcional (8-128 caracteres `[A-Za-z0-9._:-]`). Si
falta o no es válido se genera uno. Siempre se devuelve en la respuesta y aparece
como `request_id` en los logs JSON. Es distinto de `id_evento`.

Los ejemplos son ilustrativos, no eventos reales.
""".strip()

ERROR = {
    "title": "Error",
    "type": "object",
    "required": ["detail"],
    "properties": {"detail": {"type": "string", "description": "Motivo legible del error."}},
}

_RESPUESTAS_SEGURIDAD = {
    "401": "Falta `Authorization: Bearer`, o el token es inválido, expiró, o su emisor/audiencia no corresponde.",
    "403": "Token válido sin el permiso requerido, o actor/módulo del evento distinto de la identidad del token.",
    "503": "MongoDB no disponible, o verificación de tokens no configurada (falla cerrada).",
}

_UUID_EJEMPLO = "00000000-0000-4000-8000-0000000000{:02d}"


def _evento(n, modulo, accion, actor, recurso, fecha, detalles):
    return {
        "id_evento": _UUID_EJEMPLO.format(n), "modulo": modulo, "accion": accion,
        "actor_id": actor, "recurso_id": recurso, "fecha": fecha, "detalles": detalles,
    }


EJEMPLOS_EVENTO = {
    "usuarios_crear": {
        "summary": "Usuarios: alta de cuenta (snapshot después)",
        "value": _evento(1, "usuarios", "crear", "admin-ejemplo", "usuario-ejemplo-7",
                         "2026-01-15T10:00:00-06:00",
                         {"despues": {"rol": "Usuario", "activo": True}}),
    },
    "usuarios_cambiar_rol": {
        "summary": "Usuarios: cambio de rol (antes/después)",
        "value": _evento(2, "usuarios", "cambiar_rol", "admin-ejemplo", "usuario-ejemplo-7",
                         "2026-01-15T10:05:00Z",
                         {"antes": {"rol": "Usuario"}, "despues": {"rol": "Mod"}}),
    },
    "usuarios_eliminar": {
        "summary": "Usuarios: baja (snapshot capturado ANTES de borrar)",
        "value": _evento(3, "usuarios", "eliminar", "admin-ejemplo", "usuario-ejemplo-7",
                         "2026-01-15T10:10:00Z",
                         {"antes": {"rol": "Mod", "activo": True}}),
    },
    "productos_modificar": {
        "summary": "Productos: modificación del catálogo",
        "value": _evento(4, "productos", "modificar", "catalogo-ejemplo", "producto-ejemplo-42",
                         "2026-01-15T11:00:00Z",
                         {"antes": {"ubicacion": "Almacén A", "cantidad": 5},
                          "despues": {"ubicacion": "Laboratorio 3", "cantidad": 4}}),
    },
    "productos_eliminar": {
        "summary": "Productos: eliminación (snapshot antes)",
        "value": _evento(5, "productos", "eliminar", "catalogo-ejemplo", "producto-ejemplo-42",
                         "2026-01-15T11:30:00Z",
                         {"antes": {"nombre": "Proyector", "categoria": "Audiovisual"}}),
    },
    "prestamos_aprobar": {
        "summary": "Préstamos: aprobación con varios productos; actor distinto del solicitante",
        "value": _evento(6, "prestamos", "aprobar", "encargado-ejemplo", "prestamo-ejemplo-9",
                         "2026-01-15T12:00:00Z",
                         {"solicitante_id": "usuario-ejemplo-7",
                          "productos_ids": ["producto-ejemplo-42", "producto-ejemplo-43"],
                          "antes": {"estado": "solicitado"}, "despues": {"estado": "aprobado"}}),
    },
    "prestamos_devolver": {
        "summary": "Préstamos: devolución",
        "value": _evento(7, "prestamos", "devolver", "encargado-ejemplo", "prestamo-ejemplo-9",
                         "2026-01-20T09:00:00Z",
                         {"solicitante_id": "usuario-ejemplo-7",
                          "productos_ids": ["producto-ejemplo-42", "producto-ejemplo-43"],
                          "antes": {"estado": "prestado"}, "despues": {"estado": "completado"}}),
    },
}


def _registro(ejemplo, n):
    valor = deepcopy(ejemplo["value"])
    return {**valor, "id": "00000000-0000-4000-9000-0000000000{:02d}".format(n),
            "registrada_en": "2026-01-15T18:00:00.000Z", "version_esquema": 2}


def _parametro_request_id():
    # En línea (sin $ref) para que cualquier consumidor lea name/in directamente.
    return {
        "name": ENCABEZADO, "in": "header", "required": False,
        "description": "Identificador de correlación de transporte. Se genera si falta o es inválido.",
        "schema": {"type": "string", "pattern": PATRON_REQUEST_ID},
        "example": "sim-usuarios-00000000-0000-4000-8000-000000000001",
    }


def construir_openapi(app) -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    esquema = get_openapi(
        title=app.title, version=app.version, description=DESCRIPCION, routes=app.routes,
        tags=[
            {"name": "Eventos de auditoría", "description": "Contrato vigente para emisores y consultas."},
            {"name": "CRUD histórico", "description": "Compatibilidad con el Proyecto 1 (obsoleto)."},
        ],
        servers=[{
            "url": "http://audits-service.proyecto-final.svc.cluster.local:8001",
            "description": "Service de Kubernetes (DNS interno). Los emisores lo reciben por ConfigMap.",
        }],
    )
    componentes = esquema.setdefault("components", {})
    componentes.setdefault("schemas", {})["Error"] = ERROR
    componentes["headers"] = {"XRequestId": {
        "description": "Identificador de correlación usado en los logs de esta petición.",
        "schema": {"type": "string"},
    }}
    seguridad = componentes.get("securitySchemes", {}).get("BearerJWT")
    if seguridad is not None:
        seguridad["description"] = (
            "JWT firmado (algoritmo único configurado: RS256 o HS256). Claims obligatorios: "
            "`iss`, `aud`, `sub` (actor), `exp`, `iat`. Autorización: `permisos` (lista con "
            "`AUDITORIAS:GET`/`AUDITORIAS:POST`; `AUDITORIAS:PUT`/`AUDITORIAS:DELETE` solo para el "
            "CRUD histórico) y `modulos` (módulos de origen permitidos)."
        )

    for operaciones in esquema["paths"].values():
        for operacion in operaciones.values():
            operacion.setdefault("parameters", []).append(_parametro_request_id())
            respuestas = operacion.setdefault("responses", {})
            if operacion.get("security"):
                for codigo, descripcion in _RESPUESTAS_SEGURIDAD.items():
                    respuesta = respuestas.setdefault(codigo, {})
                    respuesta["description"] = descripcion
                    respuesta["content"] = {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}
            for codigo, respuesta in respuestas.items():
                respuesta.setdefault("headers", {})[ENCABEZADO] = {"$ref": "#/components/headers/XRequestId"}
                if codigo in {"404", "409"} and "content" not in respuesta:
                    respuesta["content"] = {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}

    post = esquema["paths"]["/auditorias"]["post"]
    post["summary"] = "Registrar un evento de auditoría"
    post["description"] = (
        "Registra un evento ya confirmado por el módulo emisor. El cuerpo no admite campos extra. "
        "`actor_id` debe ser el `sub` del token y `modulo` uno de sus `modulos`. "
        "Reintentar con el mismo cuerpo es seguro (200)."
    )
    post["requestBody"]["content"]["application/json"]["examples"] = EJEMPLOS_EVENTO
    respuestas = post["responses"]
    respuestas["201"]["description"] = "Evento nuevo confirmado en MongoDB."
    respuestas["201"]["content"]["application/json"]["example"] = _registro(EJEMPLOS_EVENTO["prestamos_aprobar"], 6)
    respuestas["200"]["description"] = "Reintento idéntico: devuelve el registro original (mismo `id`)."
    respuestas["409"]["description"] = "`id_evento` ya registrado para ese módulo con datos distintos."
    respuestas["409"]["content"]["application/json"]["example"] = {"detail": "El id_evento ya fue utilizado con otros datos"}

    listar = esquema["paths"]["/auditorias"]["get"]
    listar["summary"] = "Consultar eventos con filtros combinables"
    listar["description"] = (
        "Filtros opcionales combinables `modulo`, `actor_id` y `accion`; paginación `limit`/`offset`. "
        "Orden estable `fecha` desc, `id` desc. `total` cuenta el filtro antes de paginar. "
        "Requiere `AUDITORIAS:GET`."
    )
    listar["responses"]["200"]["content"]["application/json"]["example"] = {
        "items": [_registro(EJEMPLOS_EVENTO["prestamos_aprobar"], 6)], "total": 1, "limit": 50, "offset": 0,
    }
    obtener = esquema["paths"]["/auditorias/{id}"]["get"]
    obtener["summary"] = "Consultar un evento por su id de auditoría"
    obtener["description"] = "`id` es el UUID asignado por Auditorías (no el `id_evento`). Requiere `AUDITORIAS:GET`."
    obtener["responses"].setdefault("404", {
        "description": "No existe un evento con ese id.",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
        "headers": {ENCABEZADO: {"$ref": "#/components/headers/XRequestId"}},
    })
    app.openapi_schema = esquema
    return esquema

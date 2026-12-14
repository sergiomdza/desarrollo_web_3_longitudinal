import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pymongo.errors import DuplicateKeyError, PyMongoError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db import COLLECTION_NAME, close_mongo, connect_to_mongo, get_database
from app.eventos import construir_notificaciones, tipos_a_cancelar
from app.models import (
    DespachoResponse,
    ErrorDependencia,
    EventoPrestamo,
    EventoPrestamoResponse,
    NotificacionCreate,
    NotificacionListResponse,
    NotificacionResponse,
    NotificacionUpdate,
)
from app.observability import (
    EVENTOS_PRESTAMO,
    EXCLUDED_PATHS,
    NOTIFICACIONES_CREADAS,
    NOTIFICACIONES_ESTADO,
    NOTIFICACIONES_SIN_CONTACTO,
    ObservabilityMiddleware,
    configure_logging,
    current_request_id,
)
from app.usuarios import (
    DependenciaError,
    UsuarioNoEncontrado,
    close_client,
    obtener_contacto,
)

configure_logging()
logger = logging.getLogger("notificaciones")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_to_mongo()
    logger.info("Conexión con MongoDB establecida")
    yield
    await close_client()
    await close_mongo()
    logger.info("Conexión con MongoDB cerrada")


app = FastAPI(
    title="API de Notificaciones",
    description=(
        "API REST para gestionar recordatorios de devolución, "
        "alertas de vencimiento y confirmaciones relacionadas "
        "con préstamos."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Orígenes permitidos para el UI de React, separados por comas.
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mide (Prometheus) y loggea (JSON) cada petición, excepto /health y /metrics.
app.add_middleware(ObservabilityMiddleware)


@app.exception_handler(RequestValidationError)
async def log_validation_error(request: Request, exc: RequestValidationError):
    logger.warning(
        "Validación fallida",
        extra={
            "status_code": 422,
            "errores": [
                {
                    "campo": ".".join(str(p) for p in error.get("loc", [])),
                    "mensaje": error.get("msg"),
                }
                for error in exc.errors()
            ],
        },
    )
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(StarletteHTTPException)
async def log_http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path in EXCLUDED_PATHS:
        return await http_exception_handler(request, exc)

    if exc.status_code == status.HTTP_404_NOT_FOUND:
        message = "Recurso no encontrado"
    elif exc.status_code == status.HTTP_409_CONFLICT:
        message = "Conflicto con un recurso existente"
    else:
        message = "Petición rechazada"

    logger.log(
        logging.ERROR if exc.status_code >= 500 else logging.WARNING,
        message,
        extra={
            "status_code": exc.status_code,
            "detail": exc.detail,
            **request.path_params,
        },
    )
    return await http_exception_handler(request, exc)


@app.exception_handler(DependenciaError)
async def dependency_error(request: Request, exc: DependenciaError):
    # El log ERROR con la causa ya lo dejó app.usuarios; aquí solo se arma
    # la respuesta controlada (502/503/504) con un cuerpo JSON claro.
    mensajes = {
        502: "El servicio de Usuarios respondió con un error.",
        503: "El servicio de Usuarios no está disponible.",
        504: "El servicio de Usuarios tardó demasiado en responder.",
    }
    body = ErrorDependencia(
        detail=mensajes.get(exc.status_code, "Falla de una dependencia."),
        dependencia=exc.destino,
        causa=exc.causa,
        request_id=current_request_id(),
    )
    return JSONResponse(status_code=exc.status_code, content=body.model_dump())


@app.exception_handler(PyMongoError)
async def database_error(request: Request, exc: PyMongoError):
    logger.error(
        "Falla de MongoDB",
        extra={"dependencia": "mongodb", "causa": f"{type(exc).__name__}: {exc}"[:500]},
    )
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "La base de datos no está disponible.",
            "dependencia": "mongodb",
            "request_id": current_request_id(),
        },
    )


@app.exception_handler(UsuarioNoEncontrado)
async def user_not_found(request: Request, exc: UsuarioNoEncontrado):
    logger.warning(
        "Destinatario inexistente en Usuarios",
        extra={"status_code": 422, "destinatario_id": exc.user_id},
    )
    return JSONResponse(
        status_code=422,
        content={
            "detail": f"El destinatario '{exc.user_id}' no existe en Usuarios.",
            "request_id": current_request_id(),
        },
    )


ERRORES_DEPENDENCIA = {
    code: {"model": ErrorDependencia, "description": desc}
    for code, desc in (
        (502, "Usuarios respondió con error"),
        (503, "Usuarios no disponible"),
        (504, "Usuarios no respondió a tiempo"),
    )
}


def parse_object_id(notification_id: str) -> ObjectId:
    try:
        return ObjectId(notification_id)
    except (InvalidId, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El ID proporcionado no es un ObjectId válido.",
        ) from None


def serialize_notification(document: dict) -> NotificacionResponse:
    document_data = {
        key: value
        for key, value in document.items()
        if key != "_id"
    }

    return NotificacionResponse(
        id=str(document["_id"]),
        **document_data,
    )


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get(
    "/health",
    summary="Comprobar estado de la API y MongoDB",
)
async def health():
    try:
        database = get_database()
        await database.command("ping")

        return {
            "status": "ok",
            "database": "ok",
        }

    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MongoDB no disponible.",
        ) from None


@app.post(
    "/notificaciones",
    response_model=NotificacionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una notificación",
    responses={
        422: {"description": "Payload inválido o destinatario inexistente"},
        **ERRORES_DEPENDENCIA,
    },
)
async def create_notification(
    notification: NotificacionCreate,
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    # Integración: datos de contacto del destinatario desde Usuarios.
    # Si Usuarios falla se responde 502/503/504 (ver dependency_error).
    contacto = await obtener_contacto(notification.destinatario_id)

    now = datetime.now(timezone.utc)

    document = notification.model_dump()
    document["contacto"] = contacto
    document["contacto_pendiente"] = False
    document["created_at"] = now
    document["updated_at"] = None

    try:
        result = await collection.insert_one(document)

    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Ya existe una notificación con el código "
                f"'{notification.codigo}'."
            ),
        ) from None

    created = await collection.find_one(
        {"_id": result.inserted_id}
    )

    logger.info(
        "Notificación creada",
        extra={
            "notification_id": str(result.inserted_id),
            "codigo": notification.codigo,
            "tipo": notification.tipo,
            "destinatario_id": notification.destinatario_id,
        },
    )
    NOTIFICACIONES_CREADAS.labels(
        notification.tipo, notification.canal, "manual"
    ).inc()
    NOTIFICACIONES_ESTADO.labels(notification.estado).inc()

    return serialize_notification(created)


@app.get(
    "/notificaciones",
    response_model=NotificacionListResponse,
    summary="Obtener notificaciones",
)
async def list_notifications(
    skip: int = Query(
        default=0,
        ge=0,
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
    ),
    tipo: str | None = Query(
        default=None,
    ),
    estado: str | None = Query(
        default=None,
    ),
    destinatario_id: str | None = Query(
        default=None,
    ),
    prestamo_id: str | None = Query(
        default=None,
    ),
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    query = {}

    if tipo:
        query["tipo"] = tipo

    if estado:
        query["estado"] = estado

    if destinatario_id:
        query["destinatario_id"] = destinatario_id

    if prestamo_id:
        query["prestamo_id"] = prestamo_id

    total = await collection.count_documents(query)

    cursor = (
        collection
        .find(query)
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )

    documents = await cursor.to_list(length=limit)

    items = [
        serialize_notification(document)
        for document in documents
    ]

    logger.info(
        "Notificaciones listadas",
        extra={"filtros": query, "total": total, "devueltas": len(items)},
    )

    return NotificacionListResponse(
        items=items,
        total=total,
        skip=skip,
        limit=limit,
    )


@app.post(
    "/notificaciones/despachar",
    response_model=DespachoResponse,
    summary="Enviar las notificaciones programadas que ya vencieron",
)
async def dispatch_notifications():
    database = get_database()
    collection = database[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    # Todavía no hay proveedor real de email/push: "enviar" equivale
    # a marcar la notificación como enviada.
    result = await collection.update_many(
        {
            "estado": "pendiente",
            "fecha_programada": {"$lte": now},
        },
        {"$set": {"estado": "enviada", "updated_at": now}},
    )

    logger.info(
        "Notificaciones despachadas",
        extra={"despachadas": result.modified_count},
    )
    if result.modified_count:
        NOTIFICACIONES_ESTADO.labels("enviada").inc(result.modified_count)

    return DespachoResponse(despachadas=result.modified_count)


@app.get(
    "/notificaciones/{notification_id}",
    response_model=NotificacionResponse,
    summary="Obtener una notificación por ID",
)
async def get_notification(
    notification_id: str,
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    object_id = parse_object_id(notification_id)

    document = await collection.find_one(
        {"_id": object_id}
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificación no encontrada.",
        )

    logger.info(
        "Notificación consultada",
        extra={"notification_id": notification_id},
    )

    return serialize_notification(document)


@app.put(
    "/notificaciones/{notification_id}",
    response_model=NotificacionResponse,
    summary="Actualizar una notificación",
    responses=ERRORES_DEPENDENCIA,
)
async def update_notification(
    notification_id: str,
    notification: NotificacionUpdate,
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    object_id = parse_object_id(notification_id)

    updates = notification.model_dump(
        exclude_unset=True,
    )

    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se proporcionaron campos para actualizar.",
        )

    if (
        updates.get("estado") == "leida"
        and "leida_at" not in updates
    ):
        updates["leida_at"] = datetime.now(timezone.utc)

    if "destinatario_id" in updates:
        # Cambió el destinatario: se vuelven a pedir sus datos a Usuarios.
        updates["contacto"] = await obtener_contacto(updates["destinatario_id"])
        updates["contacto_pendiente"] = False

    updates["updated_at"] = datetime.now(timezone.utc)

    try:
        result = await collection.update_one(
            {"_id": object_id},
            {"$set": updates},
        )

    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe otra notificación con ese código.",
        ) from None

    if result.matched_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificación no encontrada.",
        )

    document = await collection.find_one(
        {"_id": object_id}
    )

    logger.info(
        "Notificación actualizada",
        extra={
            "notification_id": notification_id,
            "campos": sorted(k for k in updates if k != "updated_at"),
        },
    )
    if "estado" in updates:
        NOTIFICACIONES_ESTADO.labels(updates["estado"]).inc()

    return serialize_notification(document)


@app.patch(
    "/notificaciones/{notification_id}/leida",
    response_model=NotificacionResponse,
    summary="Marcar una notificación como leída",
)
async def mark_notification_read(
    notification_id: str,
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    object_id = parse_object_id(notification_id)

    now = datetime.now(timezone.utc)

    result = await collection.update_one(
        {"_id": object_id},
        {"$set": {"estado": "leida", "leida_at": now, "updated_at": now}},
    )

    if result.matched_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificación no encontrada.",
        )

    document = await collection.find_one(
        {"_id": object_id}
    )

    logger.info(
        "Notificación marcada como leída",
        extra={"notification_id": notification_id},
    )
    NOTIFICACIONES_ESTADO.labels("leida").inc()

    return serialize_notification(document)


@app.delete(
    "/notificaciones/{notification_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar una notificación",
)
async def delete_notification(
    notification_id: str,
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    object_id = parse_object_id(notification_id)

    result = await collection.delete_one(
        {"_id": object_id}
    )

    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificación no encontrada.",
        )

    logger.info(
        "Notificación eliminada",
        extra={"notification_id": notification_id},
    )

    return None


@app.post(
    "/eventos/prestamos",
    response_model=EventoPrestamoResponse,
    summary="Reaccionar a un evento del módulo de Préstamos",
    responses={422: {"description": "Payload inválido o usuario inexistente"}},
)
async def handle_loan_event(
    evento: EventoPrestamo,
):
    database = get_database()
    collection = database[COLLECTION_NAME]

    now = datetime.now(timezone.utc)
    EVENTOS_PRESTAMO.labels(evento.evento).inc()

    # Degradación controlada: si Usuarios no responde, el evento de Préstamos
    # NO falla; las notificaciones se guardan sin contacto y se marcan con
    # contacto_pendiente=True para completarlas después. Queda constancia en
    # el log (ERROR de app.usuarios + WARNING aquí) y en una métrica.
    contacto_pendiente = False
    try:
        contacto = await obtener_contacto(evento.usuario_id)
    except DependenciaError as exc:
        contacto = None
        contacto_pendiente = True
        logger.warning(
            "Evento procesado en modo degradado: notificaciones sin contacto",
            extra={
                "evento": evento.evento,
                "prestamo_id": evento.prestamo_id,
                "dependencia": exc.destino,
                "causa": exc.causa,
            },
        )

    canceladas = 0
    tipos = tipos_a_cancelar(evento)

    if tipos:
        result = await collection.update_many(
            {
                "prestamo_id": evento.prestamo_id,
                "tipo": {"$in": tipos},
                "estado": "pendiente",
            },
            {"$set": {"estado": "cancelada", "updated_at": now}},
        )
        canceladas = result.modified_count
        if canceladas:
            NOTIFICACIONES_ESTADO.labels("cancelada").inc(canceladas)

    notificaciones = []

    for notification in construir_notificaciones(evento, now):
        document = notification.model_dump()
        document["contacto"] = contacto
        document["contacto_pendiente"] = contacto_pendiente
        document["created_at"] = now
        document["updated_at"] = None

        # $setOnInsert hace el evento idempotente: si Préstamos
        # reintenta, se devuelve la notificación ya existente.
        result = await collection.update_one(
            {"codigo": notification.codigo},
            {"$setOnInsert": document},
            upsert=True,
        )

        if result.upserted_id is not None:
            NOTIFICACIONES_CREADAS.labels(
                notification.tipo, notification.canal, "evento"
            ).inc()
            NOTIFICACIONES_ESTADO.labels(notification.estado).inc()
            if contacto_pendiente:
                NOTIFICACIONES_SIN_CONTACTO.inc()

        stored = await collection.find_one(
            {"codigo": notification.codigo}
        )
        notificaciones.append(serialize_notification(stored))

    logger.info(
        "Evento de préstamo procesado",
        extra={
            "evento": evento.evento,
            "prestamo_id": evento.prestamo_id,
            "notificaciones_generadas": [n.id for n in notificaciones],
            "canceladas": canceladas,
            "contacto_pendiente": contacto_pendiente,
        },
    )

    return EventoPrestamoResponse(
        evento=evento.evento,
        prestamo_id=evento.prestamo_id,
        notificaciones=notificaciones,
        canceladas=canceladas,
        contacto_pendiente=contacto_pendiente,
    )

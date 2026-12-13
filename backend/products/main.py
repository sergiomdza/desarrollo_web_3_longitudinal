import logging
import re
from contextlib import asynccontextmanager
from typing import Any, Callable, NoReturn, Optional, Union

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pymongo import ReturnDocument
from pymongo.errors import ConnectionFailure, PyMongoError

from logging_config import ContextoRequestMiddleware, configurar_logging

# Va antes de importar `database`: si ese import falla (por ejemplo, falta una
# variable de entorno), el error ya sale en JSON.
configurar_logging()

import auditoria_client
import database
from auth import UsuarioActual, usuario_actual
from models import ESTADOS_ANTERIORES, Activo, ActivoCreate, CambioEstado, EstadoActivo
import metrics
from metrics import instrumentar

# Logger de los eventos de dominio del módulo. El formato JSON y los campos
# "timestamp", "level" y "service" los agrega logging_config.py; aquí solo
# decimos QUÉ pasó y pasamos el contexto en `extra`.
logger = logging.getLogger("categorias_ubicaciones")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Registra el inicio y el apagado del servicio (sin la URI de MongoDB)."""
    mongo_disponible = database.ping()
    logger.log(
        logging.INFO if mongo_disponible else logging.WARNING,
        "Servicio iniciado" if mongo_disponible else "Servicio iniciado sin conexión a MongoDB",
        extra={
            "version": app.version,
            "database": database.MONGO_DB_NAME,
            "mongo_disponible": mongo_disponible,
        },
    )
    if mongo_disponible:
        _migrar_estados_anteriores()
    # Métrica de negocio activos_por_estado: un hilo la lee de Mongo cada 15 s.
    detener_inventario = metrics.iniciar_inventario(
        database.contar_por_estado, [estado.value for estado in EstadoActivo]
    )
    yield
    detener_inventario.set()
    logger.info("Servicio detenido", extra={"version": app.version})


def _migrar_estados_anteriores() -> None:
    """Pasa los productos con estados del Parcial 2 a libre/prestado."""
    equivalencias = {anterior: actual.value for anterior, actual in ESTADOS_ANTERIORES.items()}
    try:
        cambios = database.migrar_estados(equivalencias)
    except PyMongoError as exc:
        logger.error(
            "No se pudieron migrar los estados de los activos",
            extra={"error_type": type(exc).__name__, "error_detail": _detalle_seguro(exc)},
        )
        return
    if cambios:
        logger.info(
            "Estados de activos migrados",
            extra={"cambios": cambios, "total": sum(cambios.values())},
        )


app = FastAPI(
    title="Categorías & Ubicaciones",
    description="Catálogo de activos: tipos de activos, ubicaciones físicas y disponibilidad por ubicación (Equipo 2).",
    version="0.2.0",
    lifespan=lifespan,
)
instrumentar(app)
# Agrega method, path y duration_ms a los logs de cada request (logging_config.py)
app.add_middleware(ContextoRequestMiddleware)


# --- Situaciones anómalas -----------------------------------------------------


@app.exception_handler(RequestValidationError)
async def log_validation_error(request: Request, exc: RequestValidationError):
    """422: registra qué campos fallaron y por qué, sin los valores enviados."""
    errores = [
        {"campo": ".".join(str(parte) for parte in error["loc"]), "motivo": error["msg"]}
        for error in exc.errors()
    ]
    logger.warning(
        "Validación fallida",
        extra={"operacion": _operacion(request), "status_code": 422, "errores": errores},
    )
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(PyMongoError)
async def log_mongo_error(request: Request, exc: PyMongoError):
    """Errores de MongoDB: la causa va dentro del mismo registro JSON, sin traceback."""
    # Mongo caído o inalcanzable -> 503; Mongo respondió con un error -> 500
    status_code = 503 if isinstance(exc, ConnectionFailure) else 500
    logger.error(
        "Error de MongoDB",
        extra={
            "operacion": _operacion(request),
            "status_code": status_code,
            "error_type": type(exc).__name__,
            "mongo_code": getattr(exc, "code", None),
            "error_detail": _detalle_seguro(exc),
        },
    )
    detail = (
        "La base de datos no está disponible"
        if status_code == 503
        else "Error interno al consultar la base de datos"
    )
    return JSONResponse(status_code=status_code, content={"detail": detail})


@app.exception_handler(auditoria_client.AuditoriaNoDisponible)
async def log_auditoria_no_disponible(request: Request, exc: auditoria_client.AuditoriaNoDisponible):
    """Auditoría caída (modo estricto): el cambio ya se revirtió; responde 502/503/504."""
    logger.error(
        "Auditoría no disponible: operación revertida",
        extra={
            "operacion": _operacion(request),
            "status_code": exc.status_code,
            "destino": auditoria_client.DESTINO,
            "motivo": exc.motivo,
            "intentos": exc.intentos,
            "duracion_llamada_ms": exc.duracion_ms,
            "error_detail": exc.detalle,
        },
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": "No se pudo registrar la operación en Auditoría; no se aplicó ningún cambio",
            "dependencia": auditoria_client.DESTINO,
            "motivo": exc.motivo,
        },
    )


def _detalle_auditoria(documento: dict[str, Any]) -> dict[str, Any]:
    return {
        "activo_id": str(documento["_id"]),
        "codigo": documento.get("codigo"),
        "nombre": documento.get("nombre"),
        "estado": documento.get("estado"),
        "categoria": (documento.get("categoria") or {}).get("nombre"),
        "ubicacion": (documento.get("ubicacion") or {}).get("nombre"),
    }


def _auditar(
    accion: str,
    documento: dict[str, Any],
    usuario: UsuarioActual,
    revertir: Callable[[], Any],
) -> None:
    """Registra el cambio en Auditoría.

    Si falla: en modo estricto revierte el cambio y relanza el error; en modo
    degradado conserva el cambio y deja un log ERROR.
    """
    try:
        auditoria_client.registrar(accion, _detalle_auditoria(documento), usuario.email)
        metrics.registrar_operacion(accion, "ok")
    except auditoria_client.AuditoriaNoDisponible as exc:
        if auditoria_client.AUDITORIA_MODO == "degradado":
            metrics.registrar_operacion(accion, "sin_auditoria")
            logger.error(
                "Auditoría no disponible: operación conservada sin registro",
                extra={
                    "accion": accion,
                    "activo_id": str(documento["_id"]),
                    "usuario": usuario.email,
                    "destino": auditoria_client.DESTINO,
                    "motivo": exc.motivo,
                    "intentos": exc.intentos,
                    "duracion_llamada_ms": exc.duracion_ms,
                    "error_detail": exc.detalle,
                    "modo": "degradado",
                },
            )
            return
        metrics.registrar_operacion(accion, "revertida")
        try:
            revertir()
        except PyMongoError as error_mongo:
            logger.critical(
                "No se pudo revertir el cambio tras fallar Auditoría",
                extra={
                    "accion": accion,
                    "activo_id": str(documento["_id"]),
                    "error_type": type(error_mongo).__name__,
                    "error_detail": _detalle_seguro(error_mongo),
                },
            )
        raise


def _operacion(request: Request) -> Optional[str]:
    """Nombre del endpoint que atendía la request (p. ej. "create_activo")."""
    endpoint = request.scope.get("endpoint")
    return getattr(endpoint, "__name__", None)


def _detalle_seguro(exc: PyMongoError) -> str:
    """Mensaje del error sin la topología del cluster ni cadenas de conexión."""
    detalle = str(exc).split(", Topology Description")[0]
    detalle = re.sub(r"mongodb(\+srv)?://\S+", "mongodb://***", detalle)
    return detalle[:300]


def _activo_no_encontrado(activo_id: str, operacion: str) -> NoReturn:
    logger.warning(
        "Activo no encontrado",
        extra={"activo_id": activo_id, "operacion": operacion, "status_code": 404},
    )
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Activo no encontrado")


def _parse_object_id(value: str) -> Union[ObjectId, str]:
    try:
        return ObjectId(value)
    except InvalidId:
        return value


def _to_activo(payload: Optional[dict[str, Any]]) -> Optional[Activo]:
    if payload is None:
        return None

    item = dict(payload)
    item["id"] = str(item.pop("_id"))
    return Activo.model_validate(item)


@app.get("/")
def default():
    return {"message": "Servicio de Categorías & Ubicaciones - Equipo 2"}


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "database": "ok" if database.ping() else "unreachable",
    }


@app.post("/activos", response_model=Activo, status_code=status.HTTP_201_CREATED)
def create_activo(activo: ActivoCreate, usuario: UsuarioActual = Depends(usuario_actual)):
    created_id = database.activos.insert_one(activo.model_dump(exclude_none=True)).inserted_id
    document = database.activos.find_one({"_id": created_id})
    _auditar("crear", document, usuario, lambda: database.activos.delete_one({"_id": created_id}))
    logger.info(
        "Activo creado",
        extra={
            "activo_id": str(created_id),
            "codigo": activo.codigo,
            "usuario": usuario.email,
            "status_code": 201,
        },
    )
    return _to_activo(document)


@app.get("/activos", response_model=list[Activo])
def list_activos(
    estado: Optional[EstadoActivo] = Query(default=None),
    categoria: Optional[str] = Query(default=None),
    ubicacion: Optional[str] = Query(default=None),
    codigo: Optional[str] = Query(default=None),
    nombre: Optional[str] = Query(default=None),
    usuario: UsuarioActual = Depends(usuario_actual),
):
    filters: dict[str, Any] = {}

    if estado is not None:
        filters["estado"] = estado.value
    if categoria:
        filters["categoria.nombre"] = {"$regex": categoria, "$options": "i"}
    if ubicacion:
        filters["ubicacion.nombre"] = {"$regex": ubicacion, "$options": "i"}
    if codigo:
        filters["codigo"] = {"$regex": codigo, "$options": "i"}
    if nombre:
        filters["nombre"] = {"$regex": nombre, "$options": "i"}

    documents = database.activos.find(filters)
    return [_to_activo(doc) for doc in documents]


@app.get("/activos/{activo_id}", response_model=Activo)
def get_activo(activo_id: str, usuario: UsuarioActual = Depends(usuario_actual)):
    document = database.activos.find_one({"_id": _parse_object_id(activo_id)})
    if document is None:
        _activo_no_encontrado(activo_id, "get_activo")
    return _to_activo(document)


@app.put("/activos/{activo_id}", response_model=Activo)
def update_activo(
    activo_id: str, activo: ActivoCreate, usuario: UsuarioActual = Depends(usuario_actual)
):
    cambios = activo.model_dump(exclude_none=True)
    anterior = database.activos.find_one_and_update(
        {"_id": _parse_object_id(activo_id)},
        {"$set": cambios},
        return_document=ReturnDocument.BEFORE,
    )
    if anterior is None:
        _activo_no_encontrado(activo_id, "update_activo")
    document = {**anterior, **cambios}
    _auditar(
        "modificar",
        document,
        usuario,
        lambda: database.activos.replace_one({"_id": anterior["_id"]}, anterior),
    )
    logger.info(
        "Activo actualizado",
        extra={
            "activo_id": activo_id,
            "codigo": activo.codigo,
            "estado": activo.estado.value,
            "usuario": usuario.email,
            "status_code": 200,
        },
    )
    return _to_activo(document)


@app.delete("/activos/{activo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_activo(activo_id: str, usuario: UsuarioActual = Depends(usuario_actual)):
    anterior = database.activos.find_one_and_delete({"_id": _parse_object_id(activo_id)})
    if anterior is None:
        _activo_no_encontrado(activo_id, "delete_activo")
    _auditar("eliminar", anterior, usuario, lambda: database.activos.insert_one(anterior))
    logger.info(
        "Activo eliminado",
        extra={"activo_id": activo_id, "usuario": usuario.email, "status_code": 204},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.patch("/activos/{activo_id}/estado", response_model=Activo)
def cambiar_estado(
    activo_id: str, cambio: CambioEstado, usuario: UsuarioActual = Depends(usuario_actual)
):
    """Marca un activo como prestado o libre. Lo llama Préstamos (equipo 4).

    - 404 si el activo no existe.
    - 409 si ya está en ese estado (p. ej. prestar algo que ya está prestado).
    """
    nuevo = cambio.estado.value
    # Filtro con estado != nuevo para que dos préstamos al mismo tiempo no
    # puedan prestar el mismo activo: solo uno de los dos lo actualiza.
    anterior = database.activos.find_one_and_update(
        {"_id": _parse_object_id(activo_id), "estado": {"$ne": nuevo}},
        {"$set": {"estado": nuevo}},
        return_document=ReturnDocument.BEFORE,
    )
    if anterior is None:
        if database.activos.find_one({"_id": _parse_object_id(activo_id)}) is None:
            _activo_no_encontrado(activo_id, "cambiar_estado")
        metrics.registrar_operacion("cambiar_estado", "conflicto")
        logger.warning(
            "Cambio de estado rechazado",
            extra={
                "activo_id": activo_id,
                "estado": nuevo,
                "usuario": usuario.email,
                "status_code": 409,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El activo ya está {nuevo}",
        )

    document = {**anterior, "estado": nuevo}
    _auditar(
        "cambiar_estado",
        document,
        usuario,
        lambda: database.activos.update_one(
            {"_id": anterior["_id"], "estado": nuevo},
            {"$set": {"estado": anterior.get("estado")}},
        ),
    )
    metrics.registrar_cambio_estado(nuevo)
    logger.info(
        "Estado de activo cambiado",
        extra={
            "activo_id": activo_id,
            "estado_anterior": anterior.get("estado"),
            "estado_nuevo": nuevo,
            "usuario": usuario.email,
            "status_code": 200,
        },
    )
    return _to_activo(document)

# Se configura antes de cualquier otro import para que todo lo que se loggee
# (incluido Uvicorn y los errores al conectar con MongoDB) salga en JSON.
from app.logging_config import get_logger, setup_logging

setup_logging()

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import Histogram
from pymongo.errors import DuplicateKeyError, PyMongoError
from prometheus_fastapi_instrumentator import Instrumentator, metrics

from app.models import AuditoriaCreate, AuditoriaCreada, AuditoriasPorUsuario, Texto
from app.auth import usuario_autenticado
from app.database import auditorias_collection

logger = get_logger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Servicio de auditorías iniciado")
    yield
    logger.info("Servicio de auditorías detenido")


app = FastAPI(lifespan=lifespan)


# Validaciones fallidas (422): se loggea qué campos fallaron, sin los valores enviados.
@app.exception_handler(RequestValidationError)
async def validacion_fallida(request: Request, exc: RequestValidationError):
    logger.warning(
        "Validación fallida",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status_code": 422,
            "errores": [
                {"campo": ".".join(str(parte) for parte in error["loc"]), "motivo": error["msg"]}
                for error in exc.errors()
            ],
        },
    )
    return await request_validation_exception_handler(request, exc)


# Errores con MongoDB: la causa va dentro del mismo registro JSON (campo "error").
@app.exception_handler(PyMongoError)
async def error_mongodb(request: Request, exc: PyMongoError):
    logger.error(
        "Error en la operación con MongoDB",
        exc_info=exc,
        extra={"method": request.method, "path": request.url.path, "status_code": 503},
    )
    return JSONResponse(status_code=503, content={"detail": "Error al comunicarse con la base de datos"})

# La librería trae el tamaño de respuesta como Summary; el proyecto lo pide como histograma.
response_size = Histogram(
    "http_response_size_bytes",
    "Tamaño de las respuestas HTTP en bytes.",
    ["handler", "method"],
    buckets=(64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 65536, 262144, 1048576),
)

Instrumentator(
    should_group_status_codes=False,              # status exacto: 200, 201, 404, 422...
    should_ignore_untemplated=True,               # rutas inexistentes no crean series
    excluded_handlers=["^/health$", "^/metrics$"],
    should_instrument_requests_inprogress=True,   # requests en curso
    inprogress_labels=True,                       # ...por método y ruta
).add(
    metrics.requests()                            # total y por status code
).add(
    metrics.latency(should_include_status=False)  # latencia (histograma, segundos)
).add(
    lambda info: response_size.labels(info.modified_handler, info.method).observe(
        int(info.response.headers.get("Content-Length", 0))
    ) if info.response is not None else None     # tamaño de respuesta (histograma, bytes)
).instrument(app).expose(app, endpoint="/metrics")


@app.get("/")
def root():
    return {"message": "API del equipo de Auditorías funcionando"}


@app.get("/health")
def health_check():
    return {"status": "workflow funcionando correctamente"}

@app.post("/auditorias", response_model=AuditoriaCreada, status_code=201,
          responses={200: {"model": AuditoriaCreada, "description": "Evento ya registrado"},
                     401: {"description": "Sesión inválida"},
                     403: {"description": "Usuario inactivo"},
                     409: {"description": "ID de evento reutilizado con otros datos"},
                     503: {"description": "Usuarios o MongoDB no disponible"}})
def create_auditoria(
    auditoria: AuditoriaCreate,
    response: Response,
    usuario: str = Depends(usuario_autenticado),
):
    datos = auditoria.model_dump(mode="python")
    datos["id_evento"] = str(auditoria.id_evento)
    # La identidad viene de Usuarios, nunca del JSON enviado por el productor.
    datos["usuario"] = usuario
    registrada_en = datetime.now(timezone.utc)
    registrada_en = registrada_en.replace(microsecond=(registrada_en.microsecond // 1000) * 1000)
    documento = {
        **datos,
        "_id": f"{auditoria.modulo}:{auditoria.id_evento}",
        "id": str(uuid4()),
        "registrada_en": registrada_en,
    }
    try:
        # _id tiene un índice único nativo en MongoDB: evita duplicados incluso
        # con solicitudes concurrentes o varias réplicas de la API.
        auditorias_collection.insert_one(documento)
    except DuplicateKeyError:
        existente = auditorias_collection.find_one({"_id": documento["_id"]})
        if existente is None or any(existente.get(campo) != valor for campo, valor in datos.items()):
            logger.warning("Conflicto al registrar auditoría", extra={"id_evento": datos["id_evento"], "status_code": 409})
            raise HTTPException(409, "El id_evento ya fue utilizado con otros datos") from None
        response.status_code = 200
        logger.info("Auditoría ya registrada", extra={"auditoria_id": existente["id"], "modulo": auditoria.modulo})
        return {campo: valor for campo, valor in existente.items() if campo != "_id"}

    logger.info("Auditoría creada", extra={"auditoria_id": documento["id"], "modulo": auditoria.modulo, "accion": auditoria.accion})
    return {campo: valor for campo, valor in documento.items() if campo != "_id"}


@app.get("/auditorias/usuario/{usuario_id}", response_model=AuditoriasPorUsuario,
         responses={401: {"description": "Sesión inválida"},
                    403: {"description": "Usuario inactivo"},
                    503: {"description": "Usuarios o MongoDB no disponible"}})
def obtener_auditorias_por_usuario(
    usuario_id: Annotated[Texto, Path(description="ID del usuario que realizó las acciones")],
    limit: int = Query(50, ge=1, le=100, description="Máximo de auditorías a devolver"),
    skip: int = Query(0, ge=0, description="Auditorías a omitir (paginación)"),
    consultado_por: str = Depends(usuario_autenticado),
):
    # Solo eventos del contrato actual: los documentos históricos del CRUD
    # anterior también tienen "usuario", pero no tienen la forma de AuditoriaCreada.
    filtro = {"usuario": usuario_id, "id_evento": {"$exists": True}}
    total = auditorias_collection.count_documents(filtro)
    auditorias = list(
        auditorias_collection.find(filtro, {"_id": 0})
        .sort([("fecha", -1), ("registrada_en", -1)])
        .skip(skip)
        .limit(limit)
    )
    logger.info("Consulta de auditorías por usuario",
                extra={"consultado_por": consultado_por, "usuario": usuario_id, "total": total, "devueltas": len(auditorias)})
    return {"usuario": usuario_id, "total": total, "limit": limit, "skip": skip, "auditorias": auditorias}

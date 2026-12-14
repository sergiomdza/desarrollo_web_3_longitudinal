# Se configura antes de cualquier otro import para que todo lo que se loggee
# (incluido Uvicorn y los errores al conectar con MongoDB) salga en JSON.
from app.logging_config import get_logger, setup_logging

setup_logging()

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import Histogram
from pymongo.errors import PyMongoError
from prometheus_fastapi_instrumentator import Instrumentator, metrics

from app import autenticacion
from app.contrato import construir_openapi
from app.correlacion import CorrelacionMiddleware, instalar_en_logs
from app import disponibilidad, observabilidad
from app.routers.auditorias import router as auditorias_router
from app.routers.legacy import router as legacy_router

# Kevin: request_id en todos los logs emitidos durante una petición.
instalar_en_logs()
logger = get_logger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Servicio de auditorías iniciado")
    # Kevin: carga la verificación JWT al arrancar; si falta, la API falla cerrada (503).
    autenticacion.inicializar_desde_entorno()
    yield
    logger.info("Servicio de auditorías detenido")


app = FastAPI(title="Auditorías", version="2.0.0", lifespan=lifespan)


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
    # No devolver valores de entrada ni excepciones de validadores: pueden
    # contener datos sensibles o números que no son representables en JSON.
    errores = [
        {campo: valor for campo, valor in error.items() if campo not in {"input", "ctx"}}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errores)})


# Errores con MongoDB: la causa va dentro del mismo registro JSON (campo "error").
# Juan Felipe: destino (host:puerto, sin credenciales), operación y tipo de error acotados,
# más el contador auditorias_mongo_errores_total. La URI completa nunca se escribe.
@app.exception_handler(PyMongoError)
async def error_mongodb(request: Request, exc: PyMongoError):
    ruta = getattr(request.scope.get("route"), "path", None)
    operacion = observabilidad.operacion_mongo(request.method, ruta)
    tipo_error = observabilidad.tipo_error_mongo(exc)
    observabilidad.registrar_error_mongo(operacion, tipo_error)
    disponibilidad.mongo.registrar_falla(exc)
    setattr(request.state, observabilidad.ESTADO_MOTIVO, "persistencia_no_disponible")
    logger.error(
        "Error en la operación con MongoDB",
        exc_info=exc,
        extra={
            "method": request.method, "path": request.url.path, "status_code": 503,
            "dependencia": "mongodb", "destino": observabilidad.destino_mongo(),
            "base_datos": os.getenv("MONGO_DB"), "coleccion": os.getenv("MONGO_COLLECTION"),
            "operacion": operacion, "tipo_error": tipo_error,
            "cortocircuito": isinstance(exc, disponibilidad.CortocircuitoAbierto),
        },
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
    # latencia (histograma, segundos). Buckets por defecto de la librería + 0.3 s (Juan
    # Felipe): 0.3 es el umbral del SLO-1, así la fracción de peticiones <= 300 ms es exacta.
    metrics.latency(should_include_status=False, buckets=(
        0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.3, 0.5, 0.75, 1.0, 2.5, 5.0, 7.5, 10.0, float("inf"),
    ))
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

# Se mantiene la instrumentación y los handlers anteriores para todas las rutas.
app.include_router(auditorias_router)
app.include_router(legacy_router)

# Kevin: X-Request-Id en todas las respuestas (el middleware más externo, después
# de la instrumentación) y contrato OpenAPI enriquecido = contrato/openapi.yaml.
# Juan Felipe: rechazos de POST /auditorias por motivo (dentro de la correlación, así
# un error no controlado se cuenta como error_interno antes de que Kevin lo convierta en 500).
app.add_middleware(observabilidad.RechazosMiddleware)
app.add_middleware(CorrelacionMiddleware)
app.openapi = lambda: construir_openapi(app)

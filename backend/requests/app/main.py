import logging

from contextlib import asynccontextmanager
from uuid import uuid4
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from .logging_config import configure_logging, current_request_id
from .metrics import setup_metrics
from .routers import requests_router, health_router

logger = logging.getLogger("requests-backend")

@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger.info(
        "Servicio iniciado",
        extra={"event": "service_started"},
    )

    logger.info(
        "Servicio iniciado",
        extra={"event": "service_started"},
    )

    yield

    logger.info(
        "Servicio apagado",
        extra={"event": "service_stopped"},
    )


app = FastAPI(lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    if request.url.path not in ("/health", "/metrics"):
        validation_errors = [
            {
                "location": error.get("loc"),
                "type": error.get("type"),
            }
            for error in exc.errors()
        ]

        logger.warning(
            "La solicitud recibida contiene datos invalidos",
            extra={
                "event": "validation_failed",
                "method": request.method,
                "path": request.url.path,
                "status_code": 422,
                "error_count": len(validation_errors),
                "validation_errors": validation_errors,
            },
        )

    return JSONResponse(
        status_code=422,
        content=jsonable_encoder({"detail": exc.errors()}),
    )


setup_metrics(app)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    current_request_id.set(request.headers.get("X-Request-Id") or str(uuid4()))
    return await call_next(request)


app.include_router(health_router.router)
app.include_router(requests_router.router)

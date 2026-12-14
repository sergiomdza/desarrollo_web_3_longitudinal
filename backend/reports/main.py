"""Punto de entrada: crea la app, configura logging y métricas y registra los routers."""

from fastapi import FastAPI

from logging_config import setup_logging

setup_logging()  # primero: todo lo que se importe después ya usa el logger JSON

from errors import register_error_handlers  # noqa: E402
from lifecycle import lifespan  # noqa: E402
from metrics import setup_metrics  # noqa: E402
from middleware import RequestContextMiddleware  # noqa: E402
from routers import estadisticas, reportes  # noqa: E402

app = FastAPI(
    title="Reportes y Analítica",
    description="Microservicio de estadísticas de uso del sistema de gestión de activos.",
    version="1.0.0",
    lifespan=lifespan,
)

setup_metrics(app)
app.add_middleware(RequestContextMiddleware)  # el último agregado es el más externo
register_error_handlers(app)
app.include_router(reportes.router)
app.include_router(estadisticas.router)


@app.get("/health")
async def health_check():
    """Solo dice si el proceso atiende. No consulta Mongo ni dependencias a propósito: si una
    falla, reiniciar nuestros pods no la arregla. Es async para no hacer fila en el pool de
    hilos, que puede estar ocupado esperando a una dependencia lenta."""
    return {"status": "ok"}

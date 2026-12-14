"""Arranque y apagado del servicio."""

import logging
import threading
from contextlib import asynccontextmanager

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import PyMongoError

import dependencias
from config import MONGO_COLLECTION, MONGO_DB
from database import mongo_client, reportes
from metrics import REPORTES_ALMACENADOS
from schemas import TIPOS_REPORTE

logger = logging.getLogger("reportes.lifecycle")

# GET /reportes ordena por fecha y puede filtrar por tipo. Sin estos índices Mongo lee la
# colección completa y la ordena en memoria en cada petición (ver carga/REPORTE.md).
INDICES = [
    IndexModel([("creado_en", DESCENDING)]),
    IndexModel([("tipo", ASCENDING), ("creado_en", DESCENDING)]),
]

INTERVALO_INVENTARIO = 15  # segundos: el mismo del scrape de Prometheus


def actualizar_inventario() -> None:
    """Refresca el gauge reportes_almacenados con lo que hay en Mongo."""
    grupos = reportes.aggregate([{"$group": {"_id": "$tipo", "total": {"$sum": 1}}}])
    totales = {g["_id"]: g["total"] for g in grupos}
    for tipo in TIPOS_REPORTE:
        REPORTES_ALMACENADOS.labels(tipo).set(totales.get(tipo, 0))


def _ciclo_mantenimiento(detener: threading.Event) -> None:
    """Corre en un hilo aparte: si Mongo no está al arrancar, se reintenta sin detener la API."""
    indices_listos = False
    while not detener.is_set():
        try:
            if not indices_listos:
                reportes.create_indexes(INDICES)  # no hace nada si ya existen
                indices_listos = True
            actualizar_inventario()
        except PyMongoError as exc:
            logger.warning("Mantenimiento de la colección pendiente: MongoDB no responde", exc_info=exc)
        detener.wait(INTERVALO_INVENTARIO)


@asynccontextmanager
async def lifespan(app):
    logger.info("Servicio iniciado", extra={"mongo_db": MONGO_DB, "mongo_collection": MONGO_COLLECTION})
    try:
        mongo_client.admin.command("ping")
        logger.info("Conexión a MongoDB verificada")
    except PyMongoError as exc:
        logger.error("No se pudo conectar a MongoDB al iniciar", exc_info=exc)
    detener = threading.Event()
    threading.Thread(target=_ciclo_mantenimiento, args=(detener,), daemon=True).start()
    yield
    detener.set()
    dependencias.cliente.close()
    mongo_client.close()
    logger.info("Servicio detenido")

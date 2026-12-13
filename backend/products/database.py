import os

from pymongo import MongoClient


def _required_env(name: str) -> str:
    """Lee una variable de entorno obligatoria; falla al arrancar si no existe."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Falta la variable de entorno requerida: {name}")
    return value


# Configuración (en Kubernetes llega vía Secret / ConfigMap)
MONGO_URI = _required_env("MONGO_URI")
MONGO_DB_NAME = _required_env("MONGO_DB_NAME")
CATEGORIAS_COLLECTION = _required_env("CATEGORIAS_COLLECTION")
UBICACIONES_COLLECTION = _required_env("UBICACIONES_COLLECTION")
ACTIVOS_COLLECTION = _required_env("ACTIVOS_COLLECTION")

# Mongo DB connection
mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
database = mongo_client[MONGO_DB_NAME]
categorias = database[CATEGORIAS_COLLECTION]
ubicaciones = database[UBICACIONES_COLLECTION]
activos = database[ACTIVOS_COLLECTION]


def migrar_estados(equivalencias: dict[str, str]) -> dict[str, int]:
    """Convierte los estados viejos guardados en Mongo a los actuales.

    Es idempotente: si ya no quedan estados viejos, no modifica nada.
    Regresa cuántos documentos cambió por cada estado viejo.
    """
    cambios = {}
    for anterior, actual in equivalencias.items():
        resultado = activos.update_many({"estado": anterior}, {"$set": {"estado": actual}})
        if resultado.modified_count:
            cambios[anterior] = resultado.modified_count
    return cambios


def contar_por_estado() -> dict[str, int]:
    """Cuántos activos hay en cada estado (para la métrica activos_por_estado)."""
    grupos = activos.aggregate([{"$group": {"_id": "$estado", "total": {"$sum": 1}}}], maxTimeMS=2000)
    return {grupo["_id"]: grupo["total"] for grupo in grupos}


def ping() -> bool:
    """Regresa True si MongoDB responde."""
    try:
        mongo_client.admin.command("ping")
        return True
    except Exception:
        return False

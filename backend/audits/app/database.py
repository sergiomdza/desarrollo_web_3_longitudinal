import os
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")
MONGO_DB = os.getenv("MONGO_DB")
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION")

if not MONGO_URI:
    raise RuntimeError("La variable de entorno MONGO_URI no está definida")

if not MONGO_DB:
    raise RuntimeError("La variable de entorno MONGO_DB no está definida")

if not MONGO_COLLECTION:
    raise RuntimeError("La variable de entorno MONGO_COLLECTION no está definida")


# Fechas aware para comparar reintentos con los valores originales en UTC.
# Todos los límites son finitos; Mongo no mantiene una petición colgada.
timeout_ms = int(os.getenv("MONGO_TIMEOUT_MS", "5000"))
if not 100 <= timeout_ms <= 30000:
    raise RuntimeError("MONGO_TIMEOUT_MS debe estar entre 100 y 30000")
mongo_client = MongoClient(
    MONGO_URI, tz_aware=True, serverSelectionTimeoutMS=timeout_ms,
    connectTimeoutMS=timeout_ms, socketTimeoutMS=timeout_ms,
    timeoutMS=timeout_ms, w="majority",
)

database = mongo_client[MONGO_DB]
auditorias_collection = database[MONGO_COLLECTION]
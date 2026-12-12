"""Preparación repetible y no destructiva de la colección de auditorías.

Uso: poetry run python -m app.schema
No se ejecuta al recibir cada petición ni inserta datos de demostración.
"""

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import CollectionInvalid

from app.models import ACCIONES_POR_MODULO


LEGACY_SCHEMA = {
    "required": ["id", "nombre", "usuario", "fecha"],
    "properties": {
        "id": {"bsonType": "int", "minimum": 1},
        "nombre": {"bsonType": "string", "minLength": 1},
        "usuario": {"bsonType": "string", "minLength": 1},
        "fecha": {"bsonType": "date"},
    },
    "not": {"required": ["version_esquema"]},
}
EVENT_SCHEMA = {
    "required": ["id", "id_evento", "modulo", "accion", "actor_id", "recurso_id",
                 "fecha", "registrada_en", "detalles", "version_esquema"],
    "properties": {
        "id": {"bsonType": "string", "pattern": "^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"},
        "id_evento": {"bsonType": "string", "pattern": "^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"},
        "modulo": {"enum": [str(m) for m in ACCIONES_POR_MODULO]},
        "accion": {"bsonType": "string"},
        "actor_id": {"bsonType": "string", "minLength": 1, "maxLength": 200},
        "recurso_id": {"bsonType": "string", "minLength": 1, "maxLength": 200},
        "fecha": {"bsonType": "date"},
        "registrada_en": {"bsonType": "date"},
        "detalles": {"bsonType": "object", "minProperties": 1},
        "version_esquema": {"enum": [2]},
    },
    "oneOf": [
        {"properties": {"modulo": {"enum": [str(modulo)]},
                        "accion": {"enum": sorted(str(a) for a in acciones)}}}
        for modulo, acciones in ACCIONES_POR_MODULO.items()
    ],
}
VALIDATOR = {"$jsonSchema": {"bsonType": "object", "oneOf": [LEGACY_SCHEMA, EVENT_SCHEMA]}}


def indices():
    orden = [("fecha", DESCENDING), ("id", DESCENDING)]
    return [
        IndexModel([("id", ASCENDING)], unique=True, name="idx_id_unico"),
        IndexModel([("modulo", ASCENDING), ("id_evento", ASCENDING)], unique=True,
                   partialFilterExpression={"version_esquema": 2}, name="idx_evento_unico"),
        IndexModel([("version_esquema", ASCENDING), *orden], name="idx_eventos_fecha_id"),
        *[
            IndexModel([("version_esquema", ASCENDING), (campo, ASCENDING), *orden],
                       name=f"idx_eventos_{campo}_fecha_id")
            for campo in ("modulo", "actor_id", "accion")
        ],
        IndexModel([("version_esquema", ASCENDING), ("modulo", ASCENDING),
                    ("actor_id", ASCENDING), ("accion", ASCENDING), *orden],
                   name="idx_eventos_filtros_fecha_id"),
    ]


def preparar_coleccion(database, nombre):
    try:
        database.create_collection(nombre, validator=VALIDATOR)
    except CollectionInvalid:
        # La colección existente permanece en su sitio: no se transforma ni borra.
        pass
    collection = database[nombre]
    # Si hay duplicados previos, fallar sin eliminarlos ni elegir uno arbitrario.
    collection.create_indexes(indices())
    database.command({
        "collMod": nombre, "validator": VALIDATOR,
        "validationLevel": "strict", "validationAction": "error",
    })
    return collection


def main():
    from app.logging_config import get_logger, setup_logging
    setup_logging()
    logger = get_logger("app")
    mongo_client = None
    try:
        from app.database import MONGO_COLLECTION, database, mongo_client
        collection = preparar_coleccion(database, MONGO_COLLECTION)
        logger.info("Esquema de auditorías preparado sin modificar documentos", extra={
            "coleccion": collection.name, "indices": list(collection.index_information()),
        })
    except Exception:
        logger.exception("No fue posible preparar el esquema de auditorías")
        raise SystemExit(1) from None
    finally:
        if mongo_client is not None:
            mongo_client.close()


if __name__ == "__main__":
    main()

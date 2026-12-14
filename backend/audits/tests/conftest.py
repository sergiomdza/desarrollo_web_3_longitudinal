import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app.dependencies import Principal, get_collection, get_principal
from app.main import app
from app.models import Modulo
from app.schema import preparar_coleccion


@pytest.fixture
def evento():
    return {
        "id_evento": str(uuid4()), "modulo": "productos", "accion": "crear",
        "actor_id": "actor-1", "recurso_id": "producto-1",
        "fecha": "2026-12-11T10:00:00.123456-06:00",
        "detalles": {"despues": {"nombre": "Proyector", "estado": "disponible"}},
    }


@pytest.fixture
def principal():
    return Principal("actor-1", frozenset({"AUDITORIAS:GET", "AUDITORIAS:POST", "AUDITORIAS:PUT", "AUDITORIAS:DELETE"}), frozenset(Modulo))


@pytest.fixture
def client(principal):
    app.dependency_overrides[get_principal] = lambda: principal
    with TestClient(app) as cliente:
        yield cliente
    app.dependency_overrides.clear()


@pytest.fixture(scope="session")
def mongo_database():
    uri = os.getenv("MONGO_TEST_URI")
    if not uri:
        # En CI las integraciones son obligatorias: omitirlas en silencio inflaría el verde.
        if os.getenv("AUDITS_REQUIRE_INTEGRATION") == "1":
            pytest.fail("AUDITS_REQUIRE_INTEGRATION=1 exige MONGO_TEST_URI (Mongo aislado de pruebas)")
        pytest.skip("Definir MONGO_TEST_URI para las pruebas de integración reales")
    # Solo se crea y elimina esta base aleatoria; se ignora la base de la URI.
    cliente = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=3000, timeoutMS=5000)
    cliente.admin.command("ping")
    nombre = "audits_test_" + uuid4().hex
    database = cliente[nombre]
    try:
        yield database
    finally:
        cliente.drop_database(nombre)
        cliente.close()


@pytest.fixture
def collection(mongo_database):
    nombre = "auditorias_" + uuid4().hex
    collection = preparar_coleccion(mongo_database, nombre)
    app.dependency_overrides[get_collection] = lambda: collection
    try:
        yield collection
    finally:
        app.dependency_overrides.pop(get_collection, None)
        mongo_database.drop_collection(nombre)


@pytest.fixture(autouse=True)
def _cortocircuito_cerrado():
    # Emiliano: el cortocircuito de MongoDB es estado de proceso; cada prueba empieza cerrada.
    from app import disponibilidad
    disponibilidad.mongo.restablecer()
    yield
    disponibilidad.mongo.restablecer()

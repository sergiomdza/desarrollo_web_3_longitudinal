"""Fixtures comunes.

- MongoDB se sustituye por mongomock_motor (base en memoria), así las
  pruebas no necesitan un Mongo real ni red.
- Usuarios (la dependencia HTTP) se simula con respx: cada prueba decide
  si responde 200, 404, se cae o tarda demasiado.
"""

import os

os.environ.setdefault("USERS_SERVICE_URL", "http://users-service.test:8000")
os.environ.setdefault("USERS_TIMEOUT_SECONDS", "0.5")
os.environ.setdefault("USERS_BACKOFF_SECONDS", "0")
os.environ.setdefault("USERS_MAX_RETRIES", "2")
# La caché se apaga por defecto para que cada prueba controle a Usuarios;
# test_cache_de_contactos la prende explícitamente.
os.environ.setdefault("USERS_CACHE_SECONDS", "0")

import httpx  # noqa: E402
import pytest  # noqa: E402
import respx  # noqa: E402
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

from app import db, usuarios  # noqa: E402
from app.main import app  # noqa: E402

USERS_URL = os.environ["USERS_SERVICE_URL"]

USUARIO = {
    "id": "6750aa000000000000000001",
    "nombre": "Ana",
    "apellido": "López",
    "email": "ana.lopez@unimodelo.edu.mx",
    "rol": "Usuario",
    "activo": True,
}


def payload(**kwargs) -> dict:
    datos = {
        "codigo": "TEST-001",
        "tipo": "notificacion_general",
        "canal": "email",
        "destinatario_id": USUARIO["id"],
        "titulo": "Aviso de prueba",
        "mensaje": "Hola desde las pruebas",
    }
    datos.update(kwargs)
    return datos


@pytest.fixture
async def database():
    mock_db = AsyncMongoMockClient()["notificaciones_test"]
    await mock_db[db.COLLECTION_NAME].create_index("codigo", unique=True)
    db._database = mock_db
    yield mock_db
    db._database = None


@pytest.fixture
async def users_api():
    """Usuarios simulado. Por defecto el usuario de prueba existe."""
    await usuarios.close_client()
    usuarios.limpiar_cache()
    with respx.mock(base_url=USERS_URL, assert_all_called=False) as mock:
        mock.get(f"/usuarios/{USUARIO['id']}", name="usuario").respond(200, json=USUARIO)
        yield mock
    await usuarios.close_client()


@pytest.fixture
async def client(database, users_api):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c

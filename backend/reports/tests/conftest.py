"""Las pruebas no necesitan Mongo ni red: Mongo se sustituye con mongomock y los otros
módulos con un transporte falso de httpx (se ejercita nuestro cliente real)."""

import os

os.environ.update(
    MONGO_URI="mongodb://usuario:secreto@mongo-prueba:27017",
    MONGO_DB="pruebas",
    MONGO_COLLECTION="reportes",
    MONGO_TIMEOUT_MS="50",
    PRESTAMOS_URL="http://prestamos",
    CATEGORIAS_URL="http://categorias",
    USUARIOS_URL="http://usuarios",
    DEP_ESPERA_BASE="0",
)

import httpx  # noqa: E402
import mongomock  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import dependencias  # noqa: E402
from main import app  # noqa: E402
from routers import reportes as router_reportes  # noqa: E402

PRESTAMOS = [
    {
        "id": "p1",
        "id_activos": [1, 2],
        "approval": "Approved",
        "status": "Lended",
        "receive_date": "2026-10-01T00:00:00Z",
        "return_date": "2026-10-05T00:00:00Z",
        "created_at": "2026-10-01T00:00:00Z",
    },
    {
        "id": "p2",
        "id_activos": [1],
        "approval": "Pending",
        "status": "Requested",
        "receive_date": "2026-11-01T00:00:00",
        "return_date": "2026-11-03T00:00:00",
        "created_at": "2026-11-01T00:00:00",
    },
]
ACTIVOS = [
    {
        "id": "a1",
        "estado": "prestado",
        "categoria": {"nombre": "Tecnología"},
        "ubicacion": {"nombre": "Aula 1"},
        "valor_adquisicion": 100.0,
    },
    {
        "id": "a2",
        "estado": "libre",
        "categoria": {"nombre": "Tecnología"},
        "ubicacion": {"nombre": "Aula 2"},
        "valor_adquisicion": 50.5,
    },
]


class ModulosFalsos:
    """Simula a los otros equipos. `respuestas[destino]` puede ser (código, json),
    una excepción de httpx, o una lista de ellas para responder distinto en cada intento."""

    def __init__(self):
        self.peticiones: list[httpx.Request] = []
        self.respuestas = {
            "prestamos": (200, PRESTAMOS),
            "categorias": (200, ACTIVOS),
            "usuarios": (200, {"id": "u1", "email": "ana@test.mx", "rol": "Admin", "activo": True}),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.peticiones.append(request)
        respuesta = self.respuestas[request.url.host]
        if isinstance(respuesta, list):
            respuesta = respuesta.pop(0)
        if isinstance(respuesta, Exception):
            raise respuesta
        codigo, cuerpo = respuesta
        return httpx.Response(codigo, json=cuerpo)

    def llamadas_a(self, destino: str) -> int:
        return sum(p.url.host == destino for p in self.peticiones)


@pytest.fixture
def modulos(monkeypatch):
    falsos = ModulosFalsos()
    monkeypatch.setattr(dependencias, "cliente", httpx.Client(transport=httpx.MockTransport(falsos)))
    return falsos


@pytest.fixture
def coleccion(monkeypatch):
    coleccion = mongomock.MongoClient(tz_aware=True).pruebas.reportes
    monkeypatch.setattr(router_reportes, "reportes", coleccion)
    return coleccion


@pytest.fixture
def api(modulos, coleccion):
    """Cliente autenticado. Sin `with`: no corre el lifespan, que busca un Mongo real."""
    return TestClient(app, headers={"Authorization": "Bearer token-valido"})


@pytest.fixture
def anonimo(modulos, coleccion):
    return TestClient(app)


@pytest.fixture
def reporte():
    return {
        "titulo": "Uso de laptops",
        "tipo": "uso_activos",
        "periodo_inicio": "2026-10-01T00:00:00Z",
        "periodo_fin": "2026-10-31T00:00:00Z",
        "generado_por": "ana",
        "metricas": {"total_prestamos": 12},
    }

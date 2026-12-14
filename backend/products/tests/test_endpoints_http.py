"""Pruebas de los endpoints por HTTP, con el TestClient de FastAPI.

A diferencia de las demás pruebas (que llaman a las funciones de main.py
directo), aquí cada request pasa por todo el stack: middlewares (métricas,
X-Request-Id, logs), la dependencia de autenticación, la validación de FastAPI
y los exception handlers. Así se prueba el código de respuesta que de verdad
recibe un cliente.

No hace falta MongoDB, Usuarios ni Auditoría:
- la colección `activos` se sustituye por una en memoria (ColeccionFalsa);
- Usuarios se simula con un mock de usuarios_client.validar_token;
- Auditoría la sustituye conftest.py por un doble (fixture auditoria_falsa).
El TestClient se usa sin `with`, así no corre el lifespan (que haría ping a Mongo).
"""

import os
import re

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

for variable in (
    "MONGO_URI",
    "MONGO_DB_NAME",
    "CATEGORIAS_COLLECTION",
    "UBICACIONES_COLLECTION",
    "ACTIVOS_COLLECTION",
):
    os.environ.setdefault(variable, "mongodb://localhost:1" if variable == "MONGO_URI" else "test")

import auditoria_client
import database
import main
import usuarios_client

ID = ObjectId("66f0d0b5e0f1d3d4ab12cd34")
TOKEN = {"Authorization": "Bearer token-de-prueba"}
ADMIN = {"id": "1", "nombre": "Ana", "apellido": "Pérez", "email": "ana@x.com", "rol": "Admin", "activo": True}

NUEVO = {
    "codigo": "ACT-100",
    "nombre": "Proyector Epson",
    "categoria": {"nombre": "Audiovisual"},
    "ubicacion": {"nombre": "Biblioteca", "sede": "Mérida", "piso": 1},
    "valor_adquisicion": 8900.0,
}


class Resultado:
    def __init__(self, inserted_id=None):
        self.inserted_id = inserted_id


class ColeccionFalsa:
    """Lo que usan los endpoints de una colección de pymongo, en memoria."""

    def __init__(self, documentos=()):
        self.documentos = {doc["_id"]: dict(doc) for doc in documentos}
        self.caida = False

    def _revisar(self):
        if self.caida:
            raise ServerSelectionTimeoutError("mongo-service:27017: timed out")

    @staticmethod
    def _coincide(doc, filtro):
        for campo, condicion in filtro.items():
            valor = doc
            for parte in campo.split("."):
                valor = (valor or {}).get(parte)
            if isinstance(condicion, dict) and "$ne" in condicion:
                if valor == condicion["$ne"]:
                    return False
            elif isinstance(condicion, dict) and "$regex" in condicion:
                if valor is None or not re.search(condicion["$regex"], str(valor), re.IGNORECASE):
                    return False
            elif valor != condicion:
                return False
        return True

    def _buscar(self, filtro):
        return next((d for d in self.documentos.values() if self._coincide(d, filtro)), None)

    def find(self, filtro):
        self._revisar()
        return [dict(d) for d in self.documentos.values() if self._coincide(d, filtro)]

    def find_one(self, filtro):
        self._revisar()
        doc = self._buscar(filtro)
        return dict(doc) if doc else None

    def insert_one(self, doc):
        self._revisar()
        doc.setdefault("_id", ObjectId())
        self.documentos[doc["_id"]] = dict(doc)
        return Resultado(doc["_id"])

    def find_one_and_update(self, filtro, cambio, return_document):
        self._revisar()
        doc = self._buscar(filtro)
        if doc is None:
            return None
        anterior = dict(doc)
        doc.update(cambio["$set"])
        return anterior

    def update_one(self, filtro, cambio):
        doc = self._buscar(filtro)
        if doc is not None:
            doc.update(cambio["$set"])

    def replace_one(self, filtro, nuevo):
        self.documentos[filtro["_id"]] = dict(nuevo)

    def find_one_and_delete(self, filtro):
        self._revisar()
        doc = self._buscar(filtro)
        return self.documentos.pop(doc["_id"]) if doc else None

    def delete_one(self, filtro):
        self.documentos.pop(filtro["_id"], None)


def _activo(estado="libre", **cambios):
    return {
        "_id": ID,
        "codigo": "ACT-001",
        "nombre": "Laptop Lenovo",
        "categoria": {"nombre": "Tecnología"},
        "ubicacion": {"nombre": "Almacén", "sede": "Mérida"},
        "estado": estado,
        "valor_adquisicion": 1500.0,
        **cambios,
    }


@pytest.fixture
def coleccion(monkeypatch):
    falsa = ColeccionFalsa([_activo()])
    monkeypatch.setattr(database, "activos", falsa)
    return falsa


@pytest.fixture
def usuarios(monkeypatch):
    """Simula /auth/validate de Usuarios. `respuesta` puede ser datos, None o una excepción."""
    estado = {"respuesta": ADMIN, "llamadas": 0}

    def validar(token):
        estado["llamadas"] += 1
        if isinstance(estado["respuesta"], Exception):
            raise estado["respuesta"]
        return estado["respuesta"]

    monkeypatch.setattr(usuarios_client, "validar_token", validar)
    return estado


@pytest.fixture
def cliente(coleccion, usuarios, monkeypatch):
    # /health hace ping a Mongo: sin esto esperaría 3 s al Mongo inexistente
    monkeypatch.setattr(database, "ping", lambda: True)
    # raise_server_exceptions=False: un error no manejado llega como 500, igual que a un cliente real
    return TestClient(main.app, raise_server_exceptions=False)


# --- 2xx: el camino feliz pasa por todo el stack ------------------------------


def test_listar_con_filtros(cliente, coleccion):
    coleccion.documentos[ObjectId()] = _activo("prestado", _id=ObjectId(), categoria={"nombre": "Mobiliario"})
    respuesta = cliente.get("/activos", params={"categoria": "tecno", "estado": "libre"}, headers=TOKEN)
    assert respuesta.status_code == 200
    assert [a["codigo"] for a in respuesta.json()] == ["ACT-001"]


def test_crear_responde_201_y_audita(cliente, coleccion, auditoria_falsa):
    respuesta = cliente.post("/activos", json=NUEVO, headers=TOKEN)
    assert respuesta.status_code == 201
    assert respuesta.json()["estado"] == "libre"
    assert ObjectId(respuesta.json()["id"]) in coleccion.documentos
    assert auditoria_falsa.eventos[0]["accion"] == "crear"


def test_regresa_el_x_request_id(cliente):
    respuesta = cliente.get(f"/activos/{ID}", headers={**TOKEN, "X-Request-Id": "prestamos-42"})
    assert respuesta.status_code == 200
    assert respuesta.headers["X-Request-Id"] == "prestamos-42"


def test_health_no_pide_token(cliente, usuarios):
    respuesta = cliente.get("/health")
    assert respuesta.status_code == 200
    assert usuarios["llamadas"] == 0


# --- 401 / 403: autenticación y permisos ---------------------------------------


def test_sin_token_es_401(cliente, usuarios):
    respuesta = cliente.get("/activos")
    assert respuesta.status_code == 401
    assert respuesta.headers["WWW-Authenticate"] == "Bearer"
    assert usuarios["llamadas"] == 0  # ni siquiera se le pregunta a Usuarios


def test_token_invalido_es_401(cliente, usuarios):
    usuarios["respuesta"] = None
    respuesta = cliente.get("/activos", headers=TOKEN)
    assert respuesta.status_code == 401
    assert respuesta.json() == {"detail": "Token inválido o vencido"}


def test_token_en_cookie_tambien_sirve(cliente):
    cliente.cookies.set("access_token", '"Bearer token-de-prueba"')
    assert cliente.get("/activos").status_code == 200


@pytest.mark.parametrize(
    "metodo,ruta,body",
    [
        ("post", "/activos", NUEVO),
        ("delete", f"/activos/{ID}", None),
        ("patch", f"/activos/{ID}/estado", {"estado": "prestado"}),
    ],
)
def test_rol_usuario_solo_puede_leer_403(cliente, usuarios, coleccion, metodo, ruta, body):
    usuarios["respuesta"] = {**ADMIN, "rol": "Usuario"}
    kwargs = {"json": body} if body is not None else {}
    respuesta = getattr(cliente, metodo)(ruta, headers=TOKEN, **kwargs)
    assert respuesta.status_code == 403
    assert coleccion.documentos[ID]["estado"] == "libre"  # no se tocó nada
    assert cliente.get("/activos", headers=TOKEN).status_code == 200  # leer sí puede


def test_usuario_inactivo_es_403(cliente, usuarios):
    usuarios["respuesta"] = {**ADMIN, "activo": False}
    assert cliente.get("/activos", headers=TOKEN).status_code == 403


# --- 404 / 409 / 422 ---------------------------------------------------------------


@pytest.mark.parametrize(
    "metodo,ruta,body",
    [
        ("get", "/activos/66f0d0b5e0f1d3d4ab12cd99", None),
        ("put", "/activos/66f0d0b5e0f1d3d4ab12cd99", NUEVO),
        ("delete", "/activos/66f0d0b5e0f1d3d4ab12cd99", None),
        ("patch", "/activos/66f0d0b5e0f1d3d4ab12cd99/estado", {"estado": "prestado"}),
        ("get", "/activos/no-es-un-object-id", None),
    ],
)
def test_activo_inexistente_es_404(cliente, metodo, ruta, body):
    kwargs = {"json": body} if body is not None else {}
    respuesta = getattr(cliente, metodo)(ruta, headers=TOKEN, **kwargs)
    assert respuesta.status_code == 404
    assert respuesta.json() == {"detail": "Activo no encontrado"}


def test_prestar_dos_veces_es_409(cliente):
    assert cliente.patch(f"/activos/{ID}/estado", json={"estado": "prestado"}, headers=TOKEN).status_code == 200
    respuesta = cliente.patch(f"/activos/{ID}/estado", json={"estado": "prestado"}, headers=TOKEN)
    assert respuesta.status_code == 409
    assert respuesta.json() == {"detail": "El activo ya está prestado"}


@pytest.mark.parametrize(
    "metodo,ruta,kwargs,campo",
    [
        ("post", "/activos", {"json": {**NUEVO, "valor_adquisicion": 0}}, "valor_adquisicion"),
        ("post", "/activos", {"json": {k: v for k, v in NUEVO.items() if k != "nombre"}}, "nombre"),
        ("post", "/activos", {"json": {**NUEVO, "estado": "disponible"}}, "estado"),
        ("get", "/activos", {"params": {"estado": "en_uso"}}, "estado"),
        ("patch", f"/activos/{ID}/estado", {"json": {"estado": "roto"}}, "estado"),
        ("patch", f"/activos/{ID}/estado", {"json": {}}, "estado"),
    ],
)
def test_datos_invalidos_son_422(cliente, coleccion, metodo, ruta, kwargs, campo):
    respuesta = getattr(cliente, metodo)(ruta, headers=TOKEN, **kwargs)
    assert respuesta.status_code == 422
    assert campo in {str(parte) for error in respuesta.json()["detail"] for parte in error["loc"]}
    assert len(coleccion.documentos) == 1  # no se guardó nada


# --- 5xx: fallas de dependencias simuladas con mocks ---------------------------


def test_usuarios_caido_es_503(cliente, usuarios):
    usuarios["respuesta"] = usuarios_client.UsuariosNoDisponible("Connection refused")
    respuesta = cliente.get("/activos", headers=TOKEN)
    assert respuesta.status_code == 503
    assert respuesta.json() == {"detail": "El servicio de usuarios no está disponible"}


@pytest.mark.parametrize(
    "status_code,motivo",
    [(503, "sin_conexion"), (504, "timeout"), (502, "respuesta_invalida")],
)
def test_auditoria_caida_responde_error_controlado_y_no_guarda(
    cliente, coleccion, auditoria_falsa, status_code, motivo
):
    auditoria_falsa.falla = auditoria_client.AuditoriaNoDisponible(motivo, status_code, "Auditoría caída", True)
    respuesta = cliente.post("/activos", json=NUEVO, headers=TOKEN)
    assert respuesta.status_code == status_code
    assert respuesta.json()["dependencia"] == "auditoria"
    assert respuesta.json()["motivo"] == motivo
    assert list(coleccion.documentos) == [ID]  # el activo nuevo se revirtió


def test_auditoria_caida_al_prestar_deja_el_activo_libre(cliente, coleccion, auditoria_falsa):
    auditoria_falsa.falla = auditoria_client.AuditoriaNoDisponible("sin_conexion", 503, "caída", True)
    respuesta = cliente.patch(f"/activos/{ID}/estado", json={"estado": "prestado"}, headers=TOKEN)
    assert respuesta.status_code == 503
    assert coleccion.documentos[ID]["estado"] == "libre"


def test_mongo_caido_es_503(cliente, coleccion):
    coleccion.caida = True
    respuesta = cliente.get("/activos", headers=TOKEN)
    assert respuesta.status_code == 503
    assert respuesta.json() == {"detail": "La base de datos no está disponible"}


def test_health_con_mongo_caido_sigue_en_200(cliente, monkeypatch):
    # Lo usan las probes de Kubernetes: el proceso está vivo aunque Mongo no
    # responda (ver la explicación de las probes en el README).
    monkeypatch.setattr(database, "ping", lambda: False)
    respuesta = cliente.get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json() == {"status": "ok", "database": "unreachable"}

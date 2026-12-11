"""Pruebas de PATCH /activos/{id}/estado (cambio de estado para Préstamos).

No necesitan MongoDB ni Usuarios: la colección se sustituye por una en memoria
y se llama al endpoint directo con un usuario fijo.
"""

import os

import pytest
from bson import ObjectId
from fastapi import HTTPException
from pydantic import ValidationError

for variable in (
    "MONGO_URI",
    "MONGO_DB_NAME",
    "CATEGORIAS_COLLECTION",
    "UBICACIONES_COLLECTION",
    "ACTIVOS_COLLECTION",
):
    os.environ.setdefault(variable, "mongodb://localhost:1" if variable == "MONGO_URI" else "test")

import database  # noqa: E402
import main  # noqa: E402
from auth import UsuarioActual  # noqa: E402
from models import CambioEstado  # noqa: E402

ID = "66f0d0b5e0f1d3d4ab12cd34"
USUARIO = UsuarioActual(id="1", email="ana@x.com", nombre="Ana", apellido="Pérez", rol="Admin")


class ColeccionFalsa:
    """Lo mínimo de una colección de pymongo que usa cambiar_estado."""

    def __init__(self, documentos):
        self.documentos = {doc["_id"]: dict(doc) for doc in documentos}

    def find_one(self, filtro):
        return self.documentos.get(filtro["_id"])

    def find_one_and_update(self, filtro, cambio, return_document):
        doc = self.documentos.get(filtro["_id"])
        if doc is None or doc["estado"] == filtro["estado"]["$ne"]:
            return None
        anterior = dict(doc)
        doc.update(cambio["$set"])
        return anterior


def _activo(estado):
    return {
        "_id": ObjectId(ID),
        "codigo": "ACT-001",
        "nombre": "Laptop Lenovo",
        "categoria": {"nombre": "Tecnología"},
        "ubicacion": {"nombre": "Almacén", "sede": "Mérida"},
        "estado": estado,
        "valor_adquisicion": 1500.0,
    }


@pytest.fixture
def coleccion(monkeypatch):
    coleccion = ColeccionFalsa([_activo("libre")])
    monkeypatch.setattr(database, "activos", coleccion)
    return coleccion


def _cambiar(estado, activo_id=ID):
    return main.cambiar_estado(activo_id, CambioEstado(estado=estado), USUARIO)


def _codigo(estado, activo_id=ID):
    with pytest.raises(HTTPException) as exc:
        _cambiar(estado, activo_id)
    return exc.value


def test_prestar_un_activo_libre(coleccion):
    assert _cambiar("prestado").estado.value == "prestado"
    assert coleccion.documentos[ObjectId(ID)]["estado"] == "prestado"


def test_devolver_un_activo_prestado(coleccion):
    coleccion.documentos[ObjectId(ID)]["estado"] = "prestado"
    assert _cambiar("libre").estado.value == "libre"


def test_prestar_dos_veces_es_409(coleccion):
    _cambiar("prestado")
    error = _codigo("prestado")
    assert error.status_code == 409
    assert error.detail == "El activo ya está prestado"


def test_activo_inexistente_es_404(coleccion):
    assert _codigo("prestado", "66f0d0b5e0f1d3d4ab12cd99").status_code == 404


def test_estado_invalido_se_rechaza():
    with pytest.raises(ValidationError):
        CambioEstado(estado="disponible")


def test_endpoint_registrado_como_patch():
    rutas = {(ruta.path, metodo) for ruta in main.app.routes for metodo in getattr(ruta, "methods", ())}
    assert ("/activos/{activo_id}/estado", "PATCH") in rutas


def test_loguea_estado_anterior_y_nuevo(coleccion, caplog):
    caplog.set_level("INFO", logger="categorias_ubicaciones")
    _cambiar("prestado")
    registro = next(r for r in caplog.records if r.getMessage() == "Estado de activo cambiado")
    assert registro.activo_id == ID
    assert registro.estado_anterior == "libre"
    assert registro.estado_nuevo == "prestado"

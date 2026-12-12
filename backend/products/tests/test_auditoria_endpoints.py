"""Endpoints de escritura con Auditoría disponible, caída (estricto) y degradada."""

import asyncio
import json
import os

import pytest
from bson import ObjectId

for variable in (
    "MONGO_URI",
    "MONGO_DB_NAME",
    "CATEGORIAS_COLLECTION",
    "UBICACIONES_COLLECTION",
    "ACTIVOS_COLLECTION",
):
    os.environ.setdefault(variable, "mongodb://localhost:1" if variable == "MONGO_URI" else "test")

import auditoria_client  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
from auth import UsuarioActual  # noqa: E402
from models import ActivoCreate, CambioEstado  # noqa: E402

ID = ObjectId("66f0d0b5e0f1d3d4ab12cd34")
USUARIO = UsuarioActual(id="1", email="ana@x.com", nombre="Ana", apellido="Pérez", rol="Admin")


class Resultado:
    def __init__(self, inserted_id=None):
        self.inserted_id = inserted_id


class ColeccionFalsa:
    def __init__(self, documentos=()):
        self.documentos = {doc["_id"]: dict(doc) for doc in documentos}

    def _coincide(self, doc, filtro):
        for campo, valor in filtro.items():
            if isinstance(valor, dict) and "$ne" in valor:
                if doc.get(campo) == valor["$ne"]:
                    return False
            elif doc.get(campo) != valor:
                return False
        return True

    def _buscar(self, filtro):
        return next((d for d in self.documentos.values() if self._coincide(d, filtro)), None)

    def insert_one(self, doc):
        doc.setdefault("_id", ObjectId())
        self.documentos[doc["_id"]] = dict(doc)
        return Resultado(doc["_id"])

    def find_one(self, filtro):
        doc = self._buscar(filtro)
        return dict(doc) if doc else None

    def find_one_and_update(self, filtro, cambio, return_document):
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
        doc = self._buscar(filtro)
        if doc is None:
            return None
        return self.documentos.pop(doc["_id"])

    def delete_one(self, filtro):
        self.documentos.pop(filtro["_id"], None)


def _activo(estado="libre"):
    return {
        "_id": ID,
        "codigo": "ACT-001",
        "nombre": "Laptop Lenovo",
        "categoria": {"nombre": "Tecnología"},
        "ubicacion": {"nombre": "Almacén", "sede": "Mérida"},
        "estado": estado,
        "valor_adquisicion": 1500.0,
    }


def _datos(**cambios):
    datos = {
        "codigo": "ACT-001",
        "nombre": "Laptop Lenovo",
        "categoria": {"nombre": "Tecnología"},
        "ubicacion": {"nombre": "Almacén", "sede": "Mérida"},
        "valor_adquisicion": 1500.0,
    }
    datos.update(cambios)
    return ActivoCreate(**datos)


def _caida(status_code=503, motivo="sin_conexion"):
    return auditoria_client.AuditoriaNoDisponible(motivo, status_code, "Sin conexión con Auditoría", True)


@pytest.fixture
def vacia(monkeypatch):
    coleccion = ColeccionFalsa()
    monkeypatch.setattr(database, "activos", coleccion)
    return coleccion


@pytest.fixture
def con_activo(monkeypatch):
    coleccion = ColeccionFalsa([_activo()])
    monkeypatch.setattr(database, "activos", coleccion)
    return coleccion


@pytest.fixture
def degradado(monkeypatch):
    monkeypatch.setattr(auditoria_client, "AUDITORIA_MODO", "degradado")


def test_crear_registra_auditoria(vacia, auditoria_falsa):
    creado = main.create_activo(_datos(), USUARIO)
    evento = auditoria_falsa.eventos[0]
    assert evento["accion"] == "crear"
    assert evento["usuario"] == "ana@x.com"
    assert evento["activo"]["activo_id"] == creado.id
    assert evento["activo"]["categoria"] == "Tecnología"


def test_modificar_eliminar_y_cambiar_estado_registran_auditoria(con_activo, auditoria_falsa):
    main.update_activo(str(ID), _datos(nombre="Laptop nueva"), USUARIO)
    main.cambiar_estado(str(ID), CambioEstado(estado="prestado"), USUARIO)
    main.delete_activo(str(ID), USUARIO)
    acciones = [evento["accion"] for evento in auditoria_falsa.eventos]
    assert acciones == ["modificar", "cambiar_estado", "eliminar"]
    assert auditoria_falsa.eventos[0]["activo"]["nombre"] == "Laptop nueva"


def test_404_no_registra_auditoria(vacia, auditoria_falsa):
    with pytest.raises(main.HTTPException):
        main.delete_activo(str(ID), USUARIO)
    assert auditoria_falsa.eventos == []


def test_crear_con_auditoria_caida_revierte(vacia, auditoria_falsa):
    auditoria_falsa.falla = _caida()
    with pytest.raises(auditoria_client.AuditoriaNoDisponible):
        main.create_activo(_datos(), USUARIO)
    assert vacia.documentos == {}


def test_modificar_con_auditoria_caida_deja_el_original(con_activo, auditoria_falsa):
    auditoria_falsa.falla = _caida(504, "timeout")
    with pytest.raises(auditoria_client.AuditoriaNoDisponible):
        main.update_activo(str(ID), _datos(nombre="Otro nombre"), USUARIO)
    assert con_activo.documentos[ID]["nombre"] == "Laptop Lenovo"


def test_eliminar_con_auditoria_caida_lo_restaura(con_activo, auditoria_falsa):
    auditoria_falsa.falla = _caida()
    with pytest.raises(auditoria_client.AuditoriaNoDisponible):
        main.delete_activo(str(ID), USUARIO)
    assert con_activo.documentos[ID]["codigo"] == "ACT-001"


def test_cambiar_estado_con_auditoria_caida_regresa_el_estado(con_activo, auditoria_falsa):
    auditoria_falsa.falla = _caida()
    with pytest.raises(auditoria_client.AuditoriaNoDisponible):
        main.cambiar_estado(str(ID), CambioEstado(estado="prestado"), USUARIO)
    assert con_activo.documentos[ID]["estado"] == "libre"


class RequestFalsa:
    scope = {"endpoint": main.create_activo}


@pytest.mark.parametrize("status_code,motivo", [(503, "sin_conexion"), (504, "timeout"), (502, "respuesta_invalida")])
def test_handler_responde_json_controlado_y_log_error(status_code, motivo, caplog):
    caplog.set_level("ERROR", logger="categorias_ubicaciones")
    error = _caida(status_code, motivo)
    error.intentos = 3

    respuesta = asyncio.run(main.log_auditoria_no_disponible(RequestFalsa(), error))

    assert respuesta.status_code == status_code
    cuerpo = json.loads(respuesta.body)
    assert cuerpo["dependencia"] == "auditoria"
    assert cuerpo["motivo"] == motivo
    registro = next(r for r in caplog.records if r.levelname == "ERROR")
    assert registro.destino == "auditoria"
    assert registro.operacion == "create_activo"
    assert registro.status_code == status_code
    assert registro.intentos == 3


def test_handler_registrado_para_auditoria_no_disponible():
    assert auditoria_client.AuditoriaNoDisponible in main.app.exception_handlers


def test_degradado_conserva_el_activo_y_loguea_error(vacia, auditoria_falsa, degradado, caplog):
    caplog.set_level("ERROR", logger="categorias_ubicaciones")
    auditoria_falsa.falla = _caida()

    creado = main.create_activo(_datos(), USUARIO)

    assert ObjectId(creado.id) in vacia.documentos
    registro = next(r for r in caplog.records if r.levelname == "ERROR")
    assert registro.modo == "degradado"
    assert registro.destino == "auditoria"
    assert registro.accion == "crear"

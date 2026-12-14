"""Cortocircuito ante MongoDB no disponible (app.disponibilidad).

Reproduce el hallazgo de la prueba en Kind con Mongo a 0 réplicas: sin cortocircuito,
cada petición esperaba MONGO_TIMEOUT_MS en un hilo y, con tráfico sostenido, el cliente
veía timeouts en lugar de 503.
"""

import io
import json
import logging
from unittest.mock import Mock

import pytest
from pymongo.errors import (
    AutoReconnect,
    NetworkTimeout,
    OperationFailure,
    ServerSelectionTimeoutError,
    WaitQueueTimeoutError,
)

from app import disponibilidad
from app.disponibilidad import Cortocircuito, CortocircuitoAbierto
from app.logging_config import JsonFormatter
from app.main import app
from app.models import PaginaAuditorias
from app.repository import AuditoriasRepository
from app.routers.auditorias import get_repository


@pytest.fixture
def repository():
    repo = Mock(spec=AuditoriasRepository)
    app.dependency_overrides[get_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(get_repository, None)


def test_falla_de_conectividad_abre_y_las_siguientes_no_tocan_mongo(client, repository, evento):
    repository.listar.side_effect = ServerSelectionTimeoutError("no disponible")
    assert client.get("/auditorias").status_code == 503
    assert repository.listar.call_count == 1
    for _ in range(5):
        respuesta = client.get("/auditorias")
        assert respuesta.status_code == 503
        assert respuesta.json() == {"detail": "Error al comunicarse con la base de datos"}
    assert client.post("/auditorias", json=evento).status_code == 503
    assert repository.listar.call_count == 1  # respuestas inmediatas, sin consultar MongoDB
    repository.crear.assert_not_called()


def test_respuesta_rapida_queda_en_log_error_y_metrica(client, repository):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("app")
    logger.addHandler(handler)
    try:
        repository.listar.side_effect = ServerSelectionTimeoutError("no disponible")
        client.get("/auditorias")
        client.get("/auditorias")
    finally:
        logger.removeHandler(handler)
    registros = [json.loads(linea) for linea in stream.getvalue().splitlines()]
    errores = [r for r in registros if r.get("message") == "Error en la operación con MongoDB"]
    assert [r["cortocircuito"] for r in errores] == [False, True]
    assert all(r["level"] == "ERROR" and r["dependencia"] == "mongodb" for r in errores)
    assert 'tipo_error="CortocircuitoAbierto"' in client.get("/metrics").text


def test_al_vencer_el_plazo_vuelve_a_probar_mongo(client, repository):
    repository.listar.side_effect = ServerSelectionTimeoutError("no disponible")
    client.get("/auditorias")
    disponibilidad.mongo.restablecer()  # equivale a que pasen MONGO_CORTE_S segundos
    repository.listar.side_effect = None
    repository.listar.return_value = PaginaAuditorias(items=[], total=0, limit=50, offset=0)
    assert client.get("/auditorias").status_code == 200


def test_errores_que_no_son_de_conectividad_no_abren():
    corte = Cortocircuito(segundos=5)
    corte.registrar_falla(OperationFailure("validación"))
    assert not corte.abierto()
    corte.registrar_falla(CortocircuitoAbierto("respuesta rápida"))
    assert not corte.abierto()  # una respuesta rápida no prolonga el corte
    corte.registrar_falla(ServerSelectionTimeoutError("caído"))
    assert corte.abierto()


def test_lentitud_bajo_sobrecarga_no_abre():
    """Estrés 13-dic: NetworkTimeout aislados no deben convertirse en 503 masivos."""
    corte = Cortocircuito(segundos=5)
    corte.registrar_falla(NetworkTimeout("timed out"))
    corte.registrar_falla(WaitQueueTimeoutError("pool lleno"))
    assert not corte.abierto()
    corte.registrar_falla(AutoReconnect("connection refused"))
    assert corte.abierto()


def test_network_timeout_responde_503_sin_cortar_las_siguientes(client, repository):
    repository.listar.side_effect = NetworkTimeout("timed out")
    assert client.get("/auditorias").status_code == 503
    assert client.get("/auditorias").status_code == 503
    assert repository.listar.call_count == 2  # cada petición vuelve a intentar MongoDB
    assert not disponibilidad.mongo.abierto()


def test_cero_segundos_desactiva():
    corte = Cortocircuito(segundos=0)
    corte.registrar_falla(ServerSelectionTimeoutError("caído"))
    assert not corte.abierto()


def test_health_no_depende_del_cortocircuito(client, repository):
    repository.listar.side_effect = ServerSelectionTimeoutError("no disponible")
    client.get("/auditorias")
    assert disponibilidad.mongo.abierto()
    assert client.get("/health").status_code == 200

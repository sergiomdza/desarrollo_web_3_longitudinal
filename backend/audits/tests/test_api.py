from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pymongo.errors import ServerSelectionTimeoutError

from app.dependencies import get_principal
from app.main import app
from app.models import ACCIONES_POR_MODULO, AuditoriaCreate, PaginaAuditorias
from app.repository import AuditoriaNoEncontrada, AuditoriasRepository, ConflictoEvento
from app.routers.auditorias import get_repository


@pytest.fixture
def repository():
    repo = Mock(spec=AuditoriasRepository)
    app.dependency_overrides[get_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(get_repository, None)


@pytest.mark.parametrize("modulo,accion", [(str(m), str(a)) for m, acciones in ACCIONES_POR_MODULO.items() for a in acciones])
def test_modelo_acepta_nueve_eventos(modulo, accion, evento):
    datos = AuditoriaCreate(**{**evento, "modulo": modulo, "accion": accion})
    assert datos.fecha.isoformat() == "2026-12-11T16:00:00.123000+00:00"


@pytest.mark.parametrize("cambio", [
    {"modulo": "reportes"}, {"accion": "aprobar"}, {"actor_id": " "},
    {"recurso_id": ""}, {"fecha": "2026-12-11T10:00:00"}, {"id_evento": "123"},
    {"detalles": {}}, {"detalles": {"lista": [{"$set": 1}]}},
    {"detalles": {"a.b": 1}}, {"detalles": {"x": 2**70}},
    {"detalles": {"x": "a" * 66000}}, {"usuario": "suplantado"},
    {"detalles": {"x": float("inf")}},
])
def test_entrada_invalida_no_llega_a_mongo(client, repository, evento, cambio):
    # Infinity no es JSON válido; se envía como texto para cubrir el parser.
    import json
    response = client.post("/auditorias", content=json.dumps({**evento, **cambio}), headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    repository.crear.assert_not_called()


@pytest.mark.parametrize("campo", ["id_evento", "modulo", "accion", "actor_id", "recurso_id", "fecha", "detalles"])
def test_campos_obligatorios(client, repository, evento, campo):
    evento.pop(campo)
    assert client.post("/auditorias", json=evento).status_code == 422
    repository.crear.assert_not_called()


def test_limite_de_profundidad(client, repository, evento):
    dato = {"fin": True}
    for _ in range(22):
        dato = {"anidado": dato}
    evento["detalles"] = dato
    assert client.post("/auditorias", json=evento).status_code == 422


def test_sin_permiso_get(client, principal, repository):
    app.dependency_overrides[get_principal] = lambda: replace(principal, permisos=frozenset())
    assert client.get("/auditorias").status_code == 403
    assert client.get(f"/auditorias/{uuid4()}").status_code == 403
    repository.listar.assert_not_called()


def test_sin_permiso_post(client, principal, repository, evento):
    app.dependency_overrides[get_principal] = lambda: replace(principal, permisos=frozenset({"AUDITORIAS:GET"}))
    assert client.post("/auditorias", json=evento).status_code == 403
    repository.crear.assert_not_called()


@pytest.mark.parametrize("cambio", [{"actor_id": "otro"}, {"modulo": "usuarios"}])
def test_no_suplanta_actor_ni_modulo(client, principal, repository, evento, cambio):
    app.dependency_overrides[get_principal] = lambda: replace(principal, modulos=frozenset()) if "modulo" in cambio else principal
    if "modulo" in cambio:
        cambio["accion"] = "crear"
    assert client.post("/auditorias", json={**evento, **cambio}).status_code == 403
    repository.crear.assert_not_called()


def test_autenticacion_falla_cerrado(client, repository, evento):
    app.dependency_overrides.pop(get_principal)
    assert client.post("/auditorias", json=evento).status_code == 401
    assert client.get("/auditorias", headers={"X-Permissions": "AUDITORIAS:GET"}).status_code == 401
    assert client.get("/auditorias", headers={"Authorization": "Bearer inventado"}).status_code == 503
    repository.crear.assert_not_called()


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "offset=100001", "actor_id=%20", "modulo=otro", "modulo=usuarios&accion=aprobar"])
def test_paginacion_y_filtros_invalidos(client, repository, query):
    assert client.get("/auditorias?" + query).status_code == 422
    repository.listar.assert_not_called()


def test_filtros_se_envian_a_repository(client, repository):
    repository.listar.return_value = PaginaAuditorias(items=[], total=0, limit=3, offset=2)
    response = client.get("/auditorias?modulo=productos&actor_id=actor-1&accion=crear&limit=3&offset=2")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 3, "offset": 2}
    repository.listar.assert_called_once_with(modulo="productos", actor_id="actor-1", accion="crear", limit=3, offset=2)


def test_no_encontrado_y_id_invalido(client, repository):
    repository.obtener.side_effect = AuditoriaNoEncontrada
    assert client.get(f"/auditorias/{uuid4()}").status_code == 404
    assert client.get("/auditorias/no-es-uuid").status_code == 422


def test_conflicto_controlado(client, repository, evento):
    repository.crear.side_effect = ConflictoEvento
    assert client.post("/auditorias", json=evento).status_code == 409


def test_mongo_caido_log_json_y_metricas(client, repository, evento, capsys):
    import io
    import json
    import logging
    from app.logging_config import JsonFormatter
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("app")
    logger.addHandler(handler)
    try:
        repository.crear.side_effect = ServerSelectionTimeoutError("no disponible")
        response = client.post("/auditorias", json=evento)
    finally:
        logger.removeHandler(handler)
    assert response.status_code == 503
    assert response.json() == {"detail": "Error al comunicarse con la base de datos"}
    registro = json.loads(stream.getvalue())
    assert registro["level"] == "ERROR"
    assert registro["error"]["type"] == "ServerSelectionTimeoutError"
    metrics = client.get("/metrics").text
    for nombre in ["http_requests_total", "http_request_duration_seconds_bucket", "http_requests_inprogress", "http_response_size_bytes_bucket"]:
        assert nombre in metrics
    assert 'handler="/auditorias"' in metrics
    assert 'status="503"' in metrics


def test_operacion_y_health_sin_autenticacion(client):
    app.dependency_overrides.pop(get_principal)
    assert client.get("/").status_code == 200
    assert client.get("/health").json() == {"status": "workflow funcionando correctamente"}
    assert client.get("/metrics").status_code == 200

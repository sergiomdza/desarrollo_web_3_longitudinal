"""Métricas de negocio y contexto de logs (Juan Felipe).

Se leen los contadores del REGISTRY real con diferencias antes/después, porque el
registro es global del proceso y otras pruebas también incrementan contadores.
"""

import io
import json
import logging
import re
from unittest.mock import Mock
from uuid import uuid4

import pytest
from prometheus_client import REGISTRY
from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError

from app import observabilidad
from app.dependencies import get_principal
from app.logging_config import JsonFormatter
from app.main import app
from app.models import AuditoriaCreate, AuditoriaEvento, PaginaAuditorias
from app.repository import AuditoriasRepository, ConflictoEvento
from app.routers.auditorias import get_repository


def valor(nombre, **labels):
    return REGISTRY.get_sample_value(nombre, labels) or 0.0


@pytest.fixture
def repository():
    repo = Mock(spec=AuditoriasRepository)
    app.dependency_overrides[get_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(get_repository, None)


def registrado(evento):
    datos = AuditoriaCreate(**evento).model_dump()
    return AuditoriaEvento(**datos, id=uuid4(), registrada_en="2026-12-11T16:00:01Z")


@pytest.fixture
def logs():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    loggers = [logging.getLogger("app"), logging.getLogger("correlacion")]
    for lg in loggers:
        lg.addHandler(handler)
    yield lambda: [json.loads(linea) for linea in stream.getvalue().splitlines() if linea]
    for lg in loggers:
        lg.removeHandler(handler)


def test_evento_nuevo_cuenta_una_vez_despues_de_persistir(client, repository, evento):
    antes = valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear")
    repository.crear.return_value = (registrado(evento), True)
    assert client.post("/auditorias", json=evento).status_code == 201
    assert valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear") == antes + 1


def test_reintento_idempotente_no_es_evento_nuevo(client, repository, evento):
    nuevos = valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear")
    duplicados = valor("auditorias_eventos_duplicados_total", modulo="productos")
    repository.crear.return_value = (registrado(evento), False)
    assert client.post("/auditorias", json=evento).status_code == 200
    assert valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear") == nuevos
    assert valor("auditorias_eventos_duplicados_total", modulo="productos") == duplicados + 1


def test_falla_de_persistencia_no_incrementa_exito(client, repository, evento, logs):
    exito = valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear")
    rechazo = valor("auditorias_eventos_rechazados_total", motivo="persistencia_no_disponible")
    errores = valor("auditorias_mongo_errores_total", operacion="registrar_evento", tipo_error="ServerSelectionTimeoutError")
    repository.crear.side_effect = ServerSelectionTimeoutError("mongo-service:27017: timed out")
    assert client.post("/auditorias", json=evento).status_code == 503
    assert valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear") == exito
    assert valor("auditorias_eventos_rechazados_total", motivo="persistencia_no_disponible") == rechazo + 1
    assert valor("auditorias_mongo_errores_total", operacion="registrar_evento", tipo_error="ServerSelectionTimeoutError") == errores + 1


@pytest.mark.parametrize("preparar,status,motivo", [
    (lambda repo, ev, p: None, 422, "validacion"),
    (lambda repo, ev, p: repo.crear.configure_mock(side_effect=ConflictoEvento), 409, "conflicto_id_evento"),
    (lambda repo, ev, p: ev.update(actor_id="otro"), 403, "prohibido"),
])
def test_rechazos_por_motivo(client, repository, evento, principal, preparar, status, motivo):
    antes = valor("auditorias_eventos_rechazados_total", motivo=motivo)
    preparar(repository, evento, principal)
    cuerpo = {"id_evento": "x"} if motivo == "validacion" else evento
    assert client.post("/auditorias", json=cuerpo).status_code == status
    assert valor("auditorias_eventos_rechazados_total", motivo=motivo) == antes + 1


def test_rechazos_de_autenticacion(client, repository, evento):
    app.dependency_overrides.pop(get_principal)
    sin_token = valor("auditorias_eventos_rechazados_total", motivo="no_autenticado")
    sin_verificador = valor("auditorias_eventos_rechazados_total", motivo="autenticacion_no_disponible")
    assert client.post("/auditorias", json=evento).status_code == 401
    assert client.post("/auditorias", json=evento, headers={"Authorization": "Bearer x"}).status_code == 503
    assert valor("auditorias_eventos_rechazados_total", motivo="no_autenticado") == sin_token + 1
    assert valor("auditorias_eventos_rechazados_total", motivo="autenticacion_no_disponible") == sin_verificador + 1


def test_lecturas_y_otras_rutas_no_cuentan_como_rechazos(client, repository):
    total = sum(valor("auditorias_eventos_rechazados_total", motivo=m) for m in observabilidad.MOTIVOS_RECHAZO)
    repository.listar.return_value = PaginaAuditorias(items=[], total=0, limit=50, offset=0)
    client.get("/auditorias")
    client.get("/auditorias?limit=0")          # 422 en una lectura
    client.post("/legacy/auditorias", json={})  # 422 en el CRUD histórico
    assert sum(valor("auditorias_eventos_rechazados_total", motivo=m) for m in observabilidad.MOTIVOS_RECHAZO) == total


def test_error_mongo_en_lectura_tiene_destino_y_operacion_sin_credenciales(client, repository, logs, monkeypatch):
    monkeypatch.setenv("MONGO_URI", "mongodb://admin:s3creta@mongo-service.proyecto-final.svc.cluster.local:27017/?authSource=admin")
    repository.listar.side_effect = AutoReconnect("connection closed")
    respuesta = client.get("/auditorias", headers={"X-Request-Id": "prueba-observabilidad-1"})
    assert respuesta.status_code == 503
    error = next(r for r in logs() if r["message"] == "Error en la operación con MongoDB")
    assert error["level"] == "ERROR"
    assert error["destino"] == "mongo-service.proyecto-final.svc.cluster.local:27017"
    assert error["operacion"] == "listar_eventos"
    assert error["tipo_error"] == "AutoReconnect"
    assert error["request_id"] == "prueba-observabilidad-1"
    assert error["error"]["type"] == "AutoReconnect" and "Traceback" in error["error"]["stacktrace"]
    assert "s3creta" not in json.dumps(error) and "admin:" not in json.dumps(error)


def test_logs_de_consulta_sin_valor_del_actor(client, repository, logs):
    repository.listar.return_value = PaginaAuditorias(items=[], total=0, limit=5, offset=0)
    client.get("/auditorias?modulo=usuarios&actor_id=persona-secreta&limit=5")
    consulta = next(r for r in logs() if r["message"] == "Consulta de auditorías")
    assert consulta["modulo"] == "usuarios" and consulta["filtro_actor"] is True
    assert "persona-secreta" not in json.dumps(consulta)


def test_metricas_expuestas_con_labels_acotados(client):
    texto = client.get("/metrics").text
    for nombre in ["auditorias_eventos_registrados_total", "auditorias_eventos_duplicados_total",
                   "auditorias_eventos_rechazados_total", "auditorias_mongo_errores_total",
                   "http_requests_total", "http_request_duration_seconds_bucket"]:
        assert f"# TYPE {nombre.removesuffix('_total').removesuffix('_bucket')}" in texto
    permitidos = {"modulo", "accion", "motivo", "operacion", "tipo_error"}
    for linea in texto.splitlines():
        if linea.startswith("auditorias_") and "{" in linea:
            etiquetas = set(re.findall(r'(\w+)="', linea))
            assert etiquetas <= permitidos, linea
    # Ningún request_id, actor ni UUID en las series de negocio.
    negocio = "\n".join(linea for linea in texto.splitlines() if linea.startswith("auditorias_"))
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", negocio)


def test_series_de_rechazo_inicializadas_en_cero(client):
    texto = client.get("/metrics").text
    for motivo in observabilidad.MOTIVOS_RECHAZO:
        assert f'auditorias_eventos_rechazados_total{{motivo="{motivo}"}}' in texto


@pytest.mark.parametrize("uri,esperado", [
    ("mongodb://admin:web3@mongo-service.proyecto-final.svc.cluster.local:27017/?authSource=admin",
     "mongo-service.proyecto-final.svc.cluster.local:27017"),
    ("mongodb://h1:27017,h2:27017/db", "h1:27017,h2:27017"),
    ("mongodb+srv://u:p%40ss@cluster.example.net/?retryWrites=true", "cluster.example.net"),
    ("", "desconocido"),
])
def test_destino_mongo_sin_credenciales(uri, esperado):
    assert observabilidad.destino_mongo(uri) == esperado


def test_catalogos_acotados():
    assert observabilidad.motivo_por_estado(201) is None
    assert observabilidad.motivo_por_estado(418) == "otro_4xx"
    assert observabilidad.motivo_por_estado(502) == "otro_5xx"
    assert observabilidad.motivo_por_estado(503, "inventado") == "autenticacion_no_disponible"
    assert observabilidad.operacion_mongo("DELETE", "/legacy/auditorias/{id}") == "crud_historico"
    assert observabilidad.operacion_mongo("PATCH", "/x") == "otra"
    assert observabilidad.tipo_error_mongo(ValueError()) == "otro"


def test_importar_la_app_no_duplica_metricas():
    import importlib
    import app.main as principal
    # El módulo se registra una vez (caché de importación); un segundo registro
    # del mismo nombre haría fallar prometheus_client con "Duplicated timeseries".
    assert principal.observabilidad is importlib.import_module("app.observabilidad")
    nombres = [m.name for m in REGISTRY.collect() if m.name.startswith("auditorias_")]
    assert len(nombres) == len(set(nombres)) == 4


def test_error_no_controlado_cuenta_error_interno(client, repository, evento):
    antes = valor("auditorias_eventos_rechazados_total", motivo="error_interno")
    exito = valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear")
    repository.crear.side_effect = RuntimeError("fallo inesperado")
    assert client.post("/auditorias", json=evento).status_code == 500
    assert valor("auditorias_eventos_rechazados_total", motivo="error_interno") == antes + 1
    assert valor("auditorias_eventos_registrados_total", modulo="productos", accion="crear") == exito


def test_histograma_de_latencia_tiene_el_umbral_del_slo(client):
    client.get("/")
    texto = client.get("/metrics").text
    assert re.search(r'http_request_duration_seconds_bucket\{[^}]*le="0\.3"', texto)

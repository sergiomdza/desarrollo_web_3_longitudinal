"""Request id, logs JSON y métricas."""

import json
import logging
import threading

import httpx
import mongomock
import pytest

import lifecycle
from logging_config import ContextFilter, JsonFormatter


@pytest.fixture
def registros():
    """Las líneas que saldrían por stdout, ya interpretadas como JSON."""
    lineas: list[dict] = []

    class Captura(logging.Handler):
        def emit(self, record):
            lineas.append(json.loads(self.format(record)))

    handler = Captura()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ContextFilter())
    raiz = logging.getLogger()
    raiz.addHandler(handler)
    yield lineas
    raiz.removeHandler(handler)


def test_health(anonimo):
    assert anonimo.get("/health").json() == {"status": "ok"}


def test_propaga_el_request_id_recibido(api, modulos, registros):
    respuesta = api.get("/estadisticas/prestamos", headers={"X-Request-Id": "rastreo-123"})
    assert respuesta.headers["x-request-id"] == "rastreo-123"
    assert modulos.peticiones[0].headers["x-request-id"] == "rastreo-123"
    llamada = next(r for r in registros if r["message"] == "Llamada a dependencia completada")
    assert llamada["request_id"] == "rastreo-123"


@pytest.mark.parametrize("recibido", [None, "con espacios", "x" * 200])
def test_genera_request_id_si_falta_o_es_invalido(api, recibido):
    headers = {"X-Request-Id": recibido} if recibido else {}
    generado = api.get("/reportes", headers=headers).headers["x-request-id"]
    assert len(generado) == 32
    assert generado != recibido


def test_log_de_dependencia_fallida(api, modulos, registros):
    modulos.respuestas["prestamos"] = httpx.ConnectError("Connection refused")
    api.get("/estadisticas/prestamos", headers={"X-Request-Id": "falla-1"})
    errores = [r for r in registros if r["level"] == "ERROR"]
    assert len(errores) == 1  # una sola línea por falla, con la causa adentro
    assert errores[0]["destino"] == "prestamos"
    assert errores[0]["motivo"] == "sin_conexion"
    assert "Connection refused" in errores[0]["error"]
    assert errores[0]["request_id"] == "falla-1"
    assert "token-valido" not in json.dumps(registros)


def test_los_logs_ocultan_la_uri_de_mongo(registros):
    logging.getLogger("prueba").error("No conecta a mongodb://admin:web3@mongo:27017")
    assert "web3" not in registros[-1]["message"]


def test_metricas_de_dependencias_y_negocio(api, reporte):
    api.get("/estadisticas/prestamos")
    api.post("/reportes", json=reporte)
    texto = api.get("/metrics").text
    assert 'dependencia_llamadas_total{app="reportes-backend",destino="prestamos",resultado="ok"}' in texto
    assert 'dependencia_duracion_segundos_bucket{app="reportes-backend",destino="prestamos"' in texto
    assert 'reportes_creados_total{app="reportes-backend",origen="manual",tipo="uso_activos"}' in texto


def test_las_metricas_usan_la_plantilla_de_la_ruta(api):
    id_ = "65a1b2c3d4e5f6a7b8c9d0e1"
    api.get(f"/reportes/{id_}")
    texto = api.get("/metrics").text
    assert 'path="/reportes/{reporte_id}"' in texto
    assert id_ not in texto


def test_gauge_de_reportes_almacenados(monkeypatch, anonimo):
    coleccion = mongomock.MongoClient().pruebas.reportes
    coleccion.insert_many([{"tipo": "prestamos"}, {"tipo": "prestamos"}])
    monkeypatch.setattr(lifecycle, "reportes", coleccion)
    lifecycle.actualizar_inventario()
    texto = anonimo.get("/metrics").text
    assert 'reportes_almacenados{app="reportes-backend",tipo="prestamos"} 2.0' in texto
    assert 'reportes_almacenados{app="reportes-backend",tipo="inventario"} 0.0' in texto


def test_crea_los_indices_al_arrancar(monkeypatch):
    coleccion = mongomock.MongoClient().pruebas.reportes
    monkeypatch.setattr(lifecycle, "reportes", coleccion)
    detener = threading.Event()
    monkeypatch.setattr(detener, "wait", lambda _: detener.set())  # una sola vuelta
    lifecycle._ciclo_mantenimiento(detener)
    assert {"creado_en_-1", "tipo_1_creado_en_-1"} <= set(coleccion.index_information())

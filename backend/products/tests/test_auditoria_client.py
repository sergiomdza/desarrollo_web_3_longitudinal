"""Pruebas del cliente de Auditoría (urlopen se sustituye por un doble)."""

import io
import json
import socket
import urllib.error

import pytest

import auditoria_client
import logging_config

pytestmark = pytest.mark.auditoria_real

ACTIVO = {"activo_id": "66f0d0b5e0f1d3d4ab12cd34", "codigo": "ACT-001", "estado": "libre"}


class RespuestaFalsa(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _http_error(codigo):
    return urllib.error.HTTPError("http://audits-service:8001/auditorias", codigo, "x", {}, None)


@pytest.fixture
def urlopen(monkeypatch):
    class Doble:
        def __init__(self):
            self.respuestas = []
            self.peticiones = []

        def __call__(self, peticion, timeout):
            self.peticiones.append((peticion, timeout))
            respuesta = self.respuestas.pop(0) if self.respuestas else RespuestaFalsa(b"{}")
            if isinstance(respuesta, BaseException):
                raise respuesta
            return respuesta

    doble = Doble()
    monkeypatch.setattr(auditoria_client.urllib.request, "urlopen", doble)
    monkeypatch.setattr(auditoria_client.time, "sleep", lambda segundos: None)
    return doble


def test_registra_el_evento_con_timeout_y_campos(urlopen):
    auditoria_client.registrar("crear", ACTIVO, "ana@x.com")

    peticion, timeout = urlopen.peticiones[0]
    cuerpo = json.loads(peticion.data)
    assert peticion.get_method() == "POST"
    assert peticion.full_url == f"{auditoria_client.AUDITORIA_URL}/auditorias"
    assert timeout == auditoria_client.AUDITORIA_TIMEOUT_SEGUNDOS
    assert cuerpo["accion"] == "crear"
    assert cuerpo["modulo"] == "productos"
    assert cuerpo["usuario"] == "ana@x.com"
    assert cuerpo["detalle"] == ACTIVO
    assert isinstance(cuerpo["id"], int) and cuerpo["fecha"]


def test_propaga_x_request_id(urlopen, monkeypatch):
    monkeypatch.setattr(auditoria_client, "request_id_actual", lambda: "abc-123")
    auditoria_client.registrar("eliminar", ACTIVO, "ana@x.com")
    peticion, _ = urlopen.peticiones[0]
    assert peticion.get_header("X-request-id") == "abc-123"


def test_sin_request_en_curso_no_manda_x_request_id(urlopen):
    assert logging_config.request_id_actual() is None
    auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    peticion, _ = urlopen.peticiones[0]
    assert peticion.get_header("X-request-id") is None


def test_409_cuenta_como_registrado(urlopen):
    urlopen.respuestas = [_http_error(409)]
    auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    assert len(urlopen.peticiones) == 1


def test_reintenta_un_500_y_luego_registra(urlopen):
    urlopen.respuestas = [_http_error(500), RespuestaFalsa(b"{}")]
    auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    assert len(urlopen.peticiones) == 2
    primero, segundo = (json.loads(p.data) for p, _ in urlopen.peticiones)
    assert primero["id"] == segundo["id"]


def test_timeout_agota_reintentos_y_es_504(urlopen):
    urlopen.respuestas = [urllib.error.URLError(socket.timeout("timed out"))] * 3
    with pytest.raises(auditoria_client.AuditoriaNoDisponible) as exc:
        auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    assert exc.value.status_code == 504
    assert exc.value.motivo == "timeout"
    assert exc.value.intentos == 1 + auditoria_client.AUDITORIA_REINTENTOS


def test_timeout_directo_del_socket_es_504(urlopen):
    urlopen.respuestas = [TimeoutError()] * 3
    with pytest.raises(auditoria_client.AuditoriaNoDisponible) as exc:
        auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    assert exc.value.status_code == 504


def test_sin_conexion_es_503(urlopen):
    urlopen.respuestas = [urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))] * 3
    with pytest.raises(auditoria_client.AuditoriaNoDisponible) as exc:
        auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    assert exc.value.status_code == 503
    assert exc.value.motivo == "sin_conexion"


def test_error_4xx_es_502_y_no_se_reintenta(urlopen):
    urlopen.respuestas = [_http_error(422)]
    with pytest.raises(auditoria_client.AuditoriaNoDisponible) as exc:
        auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    assert exc.value.status_code == 502
    assert exc.value.intentos == 1
    assert len(urlopen.peticiones) == 1


def test_loguea_cada_reintento(urlopen, caplog):
    caplog.set_level("WARNING", logger="categorias_ubicaciones")
    urlopen.respuestas = [_http_error(503), RespuestaFalsa(b"{}")]
    auditoria_client.registrar("crear", ACTIVO, "ana@x.com")
    reintento = next(r for r in caplog.records if r.getMessage() == "Reintentando llamada a Auditoría")
    assert reintento.destino == "auditoria"
    assert reintento.intento == 1

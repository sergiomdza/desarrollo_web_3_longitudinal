"""Métricas de negocio y de dependencias (sección 3.5 del proyecto final)."""

import socket
import threading
import urllib.error

import pytest
from prometheus_client import REGISTRY

# Reutiliza la colección falsa y los datos de las pruebas de endpoints
# (ese módulo también pone las variables de entorno de Mongo antes de importar main).
from test_auditoria_endpoints import ID, USUARIO, ColeccionFalsa, _activo, _caida, _datos

import auditoria_client
import auth
import database
import main
import metrics
import usuarios_client
from models import CambioEstado


def _valor(nombre, **labels):
    return REGISTRY.get_sample_value(nombre, labels) or 0.0


def _operaciones(operacion, resultado):
    return _valor("catalogo_operaciones_total", operacion=operacion, resultado=resultado)


def _llamadas(destino, resultado):
    return _valor("dependencia_llamadas_total", destino=destino, resultado=resultado)


@pytest.fixture
def coleccion(monkeypatch):
    falsa = ColeccionFalsa([_activo()])
    monkeypatch.setattr(database, "activos", falsa)
    return falsa


# --- Negocio ------------------------------------------------------------------


def test_operaciones_exitosas_cuentan_ok(coleccion, auditoria_falsa):
    antes = {op: _operaciones(op, "ok") for op in ("crear", "modificar", "cambiar_estado", "eliminar")}

    main.create_activo(_datos(codigo="ACT-002"), USUARIO)
    main.update_activo(str(ID), _datos(nombre="Otro"), USUARIO)
    main.cambiar_estado(str(ID), CambioEstado(estado="prestado"), USUARIO)
    main.delete_activo(str(ID), USUARIO)

    for operacion, valor in antes.items():
        assert _operaciones(operacion, "ok") == valor + 1


def test_auditoria_caida_en_estricto_cuenta_revertida(coleccion, auditoria_falsa):
    antes = _operaciones("crear", "revertida")
    auditoria_falsa.falla = _caida()

    with pytest.raises(auditoria_client.AuditoriaNoDisponible):
        main.create_activo(_datos(codigo="ACT-003"), USUARIO)

    assert _operaciones("crear", "revertida") == antes + 1


def test_auditoria_caida_en_degradado_cuenta_sin_auditoria(coleccion, auditoria_falsa, monkeypatch):
    monkeypatch.setattr(auditoria_client, "AUDITORIA_MODO", "degradado")
    antes = _operaciones("modificar", "sin_auditoria")
    auditoria_falsa.falla = _caida()

    main.update_activo(str(ID), _datos(nombre="Otro"), USUARIO)

    assert _operaciones("modificar", "sin_auditoria") == antes + 1


def test_prestar_y_devolver_cuentan_cambios_de_estado_y_conflictos(coleccion, auditoria_falsa):
    prestamos = _valor("activos_cambios_estado_total", estado="prestado")
    devoluciones = _valor("activos_cambios_estado_total", estado="libre")
    conflictos = _operaciones("cambiar_estado", "conflicto")

    main.cambiar_estado(str(ID), CambioEstado(estado="prestado"), USUARIO)
    with pytest.raises(main.HTTPException):  # ya estaba prestado -> 409
        main.cambiar_estado(str(ID), CambioEstado(estado="prestado"), USUARIO)
    main.cambiar_estado(str(ID), CambioEstado(estado="libre"), USUARIO)

    assert _valor("activos_cambios_estado_total", estado="prestado") == prestamos + 1
    assert _valor("activos_cambios_estado_total", estado="libre") == devoluciones + 1
    assert _operaciones("cambiar_estado", "conflicto") == conflictos + 1


def test_inventario_por_estado_y_sin_datos_si_mongo_falla():
    metrics.actualizar_inventario({"libre": 7, "prestado": 3, "baja": 1}, ["libre", "prestado"])
    assert _valor("activos_por_estado", estado="libre") == 7
    assert _valor("activos_por_estado", estado="prestado") == 3
    assert REGISTRY.get_sample_value("activos_por_estado", {"estado": "baja"}) is None

    metrics.actualizar_inventario(None, ["libre", "prestado"])
    assert REGISTRY.get_sample_value("activos_por_estado", {"estado": "libre"}) is None


def test_hilo_de_inventario_actualiza_y_sobrevive_a_errores():
    llamadas = []
    listo = threading.Event()

    def contar():
        llamadas.append(1)
        if len(llamadas) == 1:
            raise RuntimeError("Mongo caído")
        listo.set()
        return {"libre": 4}

    detener = metrics.iniciar_inventario(contar, ["libre", "prestado"], intervalo=0.01)
    try:
        assert listo.wait(2)
    finally:
        detener.set()
    assert _valor("activos_por_estado", estado="libre") == 4


# --- Dependencias: Auditoría --------------------------------------------------


@pytest.fixture
def urlopen_auditoria(monkeypatch):
    respuestas = []

    def doble(peticion, timeout):
        respuesta = respuestas.pop(0)
        if isinstance(respuesta, BaseException):
            raise respuesta
        return respuesta

    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(auditoria_client.urllib.request, "urlopen", doble)
    monkeypatch.setattr(auditoria_client.time, "sleep", lambda segundos: None)
    return respuestas, Ok


@pytest.mark.auditoria_real
def test_auditoria_cuenta_cada_intento_por_resultado(urlopen_auditoria):
    respuestas, Ok = urlopen_auditoria
    timeouts = _llamadas("auditoria", "timeout")
    ok = _llamadas("auditoria", "ok")
    duraciones = _valor("dependencia_llamada_duracion_seconds_count", destino="auditoria")
    respuestas.extend([urllib.error.URLError(socket.timeout("timed out")), Ok()])

    auditoria_client.registrar("crear", {"activo_id": "x"}, "ana@x.com")

    assert _llamadas("auditoria", "timeout") == timeouts + 1
    assert _llamadas("auditoria", "ok") == ok + 1
    assert _valor("dependencia_llamada_duracion_seconds_count", destino="auditoria") == duraciones + 2


@pytest.mark.auditoria_real
def test_auditoria_sin_conexion_cuenta_cada_reintento(urlopen_auditoria):
    respuestas, _ = urlopen_auditoria
    antes = _llamadas("auditoria", "sin_conexion")
    respuestas.extend([urllib.error.URLError(ConnectionRefusedError(111, "refused"))] * 3)

    with pytest.raises(auditoria_client.AuditoriaNoDisponible):
        auditoria_client.registrar("crear", {"activo_id": "x"}, "ana@x.com")

    assert _llamadas("auditoria", "sin_conexion") == antes + 3  # 1 intento + 2 reintentos


# --- Dependencias: Usuarios ---------------------------------------------------


def _urlopen_que_lanza(monkeypatch, error):
    def doble(peticion, timeout):
        raise error

    monkeypatch.setattr(usuarios_client.urllib.request, "urlopen", doble)


@pytest.mark.parametrize(
    "error,resultado",
    [
        (urllib.error.URLError(socket.timeout("timed out")), "timeout"),
        (TimeoutError(), "timeout"),
        (urllib.error.URLError(ConnectionRefusedError(111, "refused")), "sin_conexion"),
        (urllib.error.HTTPError("http://users", 500, "x", {}, None), "respuesta_invalida"),
    ],
)
def test_usuarios_cuenta_fallas_por_motivo(monkeypatch, error, resultado):
    _urlopen_que_lanza(monkeypatch, error)
    antes = _llamadas("usuarios", resultado)

    with pytest.raises(usuarios_client.UsuariosNoDisponible) as exc:
        usuarios_client.validar_token("tok")

    assert exc.value.motivo == resultado
    assert _llamadas("usuarios", resultado) == antes + 1


def test_usuarios_token_invalido_no_es_falla_de_la_dependencia(monkeypatch):
    _urlopen_que_lanza(monkeypatch, urllib.error.HTTPError("http://users", 401, "x", {}, None))
    antes = _llamadas("usuarios", "token_invalido")

    assert usuarios_client.validar_token("tok") is None

    assert _llamadas("usuarios", "token_invalido") == antes + 1


def test_usuarios_caido_deja_log_error_con_destino_y_sin_token(monkeypatch, caplog):
    from starlette.requests import Request

    _urlopen_que_lanza(monkeypatch, urllib.error.URLError(socket.timeout("timed out")))
    caplog.set_level("ERROR", logger="categorias_ubicaciones")
    request = Request(
        {"type": "http", "method": "GET", "path": "/activos", "headers": [(b"authorization", b"Bearer secreto-xyz")]}
    )

    with pytest.raises(main.HTTPException) as exc:
        auth.usuario_actual(request)

    assert exc.value.status_code == 503
    registro = next(r for r in caplog.records if r.levelname == "ERROR")
    assert registro.destino == "usuarios"
    assert registro.motivo == "timeout"
    assert "secreto-xyz" not in caplog.text


def test_metrics_expone_las_metricas_nuevas():
    texto = metrics.generate_latest().decode()
    for nombre in (
        "catalogo_operaciones_total",
        "activos_cambios_estado_total",
        "activos_por_estado",
        "dependencia_llamadas_total",
        "dependencia_llamada_duracion_seconds_bucket",
    ):
        assert f"# TYPE {nombre.removesuffix('_bucket').removesuffix('_total')}" in texto

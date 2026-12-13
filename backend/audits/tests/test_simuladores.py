"""Emisores simulados: reintentos acotados, fallas controladas y cadena con la API.

Pruebas unitarias con transportes simulados (mock) y la API real en proceso. La
demostración con procesos/pods separados y HTTP real está en docs/integracion.md.
"""

import asyncio
import json
import logging
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import autenticacion
from app.autenticacion import ConfiguracionJWT, VerificadorJWT
from app.main import app as api
from app.models import ACCIONES_POR_MODULO, AuditoriaCreate, AuditoriaEvento, Modulo
from app.repository import ConflictoEvento
from app.routers.auditorias import get_repository
from simuladores import tokens as emisor_tokens
from simuladores.cliente_auditorias import ClienteAuditorias
from simuladores.configuracion import ConfiguracionInvalida, ConfigSimulador, desde_entorno
from simuladores.dominio import ErrorNegocio, crear_negocio
from simuladores.servicio import crear_app

URL = "http://audits-service.proyecto-final.svc.cluster.local:8001"


class AuditoriasFalsa:
    """Auditorías mínima con deduplicación por (modulo, id_evento), para MockTransport."""

    def __init__(self, guion=()):
        self.guion = list(guion)    # fallas a devolver antes de atender: 503, "timeout", "conexion", "perdida"
        self.recibidas: list[httpx.Request] = []
        self.guardados: dict = {}

    def __call__(self, request: httpx.Request):
        self.recibidas.append(request)
        falla = self.guion.pop(0) if self.guion else None
        if falla == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        if falla == "conexion":
            raise httpx.ConnectError("Connection refused", request=request)
        if isinstance(falla, int):
            return httpx.Response(falla, json={"detail": "falla simulada"})
        evento = json.loads(request.content)
        clave = (evento["modulo"], evento["id_evento"])
        if clave in self.guardados:
            original = self.guardados[clave]
            if {k: original[k] for k in evento} != evento:
                return httpx.Response(409, json={"detail": "El id_evento ya fue utilizado con otros datos"})
            return httpx.Response(200, json=original)
        self.guardados[clave] = {**evento, "id": str(uuid4())}
        if falla == "perdida":   # guardado, pero la respuesta se pierde en la red
            raise httpx.ReadTimeout("respuesta perdida", request=request)
        return httpx.Response(201, json=self.guardados[clave])


def _config(modulo="usuarios", **cambios):
    tokens = {"usuarios": {"admin-sim-1": "t-admin1", "admin-sim-2": "t-admin2"},
              "productos": {"catalogo-sim-1": "t-cat1"},
              "prestamos": {"solicitante-sim-1": "t-sol", "encargado-sim-1": "t-enc"}}[modulo]
    base = dict(modulo=Modulo(modulo), auditorias_url=URL, tokens=tokens, reintentos=3,
                espera_base_s=0.25, espera_max_s=2.0)
    return ConfigSimulador(**{**base, **cambios})


def _simulador(falsa, modulo="usuarios", esperas=None, **cambios):
    esperas = [] if esperas is None else esperas

    async def dormir(segundos):
        esperas.append(segundos)

    aplicacion = crear_app(_config(modulo, **cambios), transport=httpx.MockTransport(falsa), dormir=dormir)
    return TestClient(aplicacion), esperas


def test_configuracion_desde_entorno(tmp_path):
    archivo = tmp_path / "tokens.json"
    archivo.write_text(json.dumps({"admin-sim-1": "token-secreto-prueba"}))
    config = desde_entorno({"SIMULADOR_MODULO": "usuarios", "AUDITORIAS_URL": URL + "/",
                            "SIMULADOR_TOKENS_FILE": str(archivo), "SIMULADOR_REINTENTOS": "2"})
    assert config.auditorias_url == URL and config.reintentos == 2 and config.servicio == "simulador-usuarios"
    assert "token-secreto-prueba" not in repr(config)   # los tokens no aparecen en repr/logs


@pytest.mark.parametrize("env", [
    {"SIMULADOR_MODULO": "reportes"},
    {"AUDITORIAS_URL": ""},                         # sin URL por defecto: debe configurarse
    {"AUDITORIAS_URL": "audits-service:8001"},
    {"SIMULADOR_TOKENS_JSON": ""},
    {"SIMULADOR_TOKENS_JSON": "[1]"},
    {"SIMULADOR_REINTENTOS": "50"},                 # reintentos acotados
    {"AUDITORIAS_TIMEOUT_LECTURA_S": "0"},          # sin esperas infinitas
    {"AUDITORIAS_TIMEOUT_CONEXION_S": "abc"},
])
def test_configuracion_invalida(env):
    base = {"SIMULADOR_MODULO": "usuarios", "AUDITORIAS_URL": URL, "SIMULADOR_TOKENS_JSON": '{"a": "b"}'}
    with pytest.raises(ConfiguracionInvalida):
        desde_entorno({**base, **env})


def test_falla_temporal_y_recuperacion_sin_duplicado():
    falsa = AuditoriasFalsa(["conexion", 503, "perdida"])
    cliente, esperas = _simulador(falsa)
    with cliente:
        respuesta = cliente.post("/simulacion/operaciones", json={"accion": "crear", "actor_id": "admin-sim-1"},
                                 headers={"X-Request-Id": "sim-usuarios-prueba-0001"})
    cuerpo = respuesta.json()
    assert respuesta.status_code == 201, cuerpo
    assert cuerpo["auditoria"]["intentos"] == 4 and cuerpo["auditoria"]["nuevo"] is False   # 200: ya estaba
    assert len(falsa.guardados) == 1                                  # sin duplicado
    assert len({r.content for r in falsa.recibidas}) == 1             # mismo cuerpo (id_evento y fecha)
    assert {r.headers["X-Request-Id"] for r in falsa.recibidas} == {"sim-usuarios-prueba-0001"}
    assert {r.headers["Authorization"] for r in falsa.recibidas} == {"Bearer t-admin1"}
    assert len(esperas) == 3 and all(0 < e <= 2.0 for e in esperas)
    assert esperas[0] <= 0.25 and esperas[1] <= 0.5 and esperas[2] <= 1.0   # espera creciente con tope


@pytest.mark.parametrize("estado", [400, 401, 403, 404, 409, 422])
def test_no_reintenta_errores_definitivos(estado, caplog):
    falsa = AuditoriasFalsa([estado])
    cliente, esperas = _simulador(falsa)
    with caplog.at_level(logging.ERROR, logger="simulador"), cliente:
        respuesta = cliente.post("/simulacion/operaciones", json={"accion": "crear", "actor_id": "admin-sim-1"})
    assert respuesta.status_code == 502
    cuerpo = respuesta.json()
    assert cuerpo["error"] == "auditorias_rechazo_evento" and cuerpo["auditoria"]["estado_http"] == estado
    assert cuerpo["auditoria"]["pendiente"] is False
    assert len(falsa.recibidas) == 1 and esperas == []
    assert any(r.estado_http == estado for r in caplog.records if hasattr(r, "estado_http"))


@pytest.mark.parametrize("falla,estado_esperado", [("conexion", 503), ("timeout", 504), (503, 502), (500, 502)])
def test_auditorias_caido_error_controlado_y_log_error(falla, estado_esperado, caplog):
    falsa = AuditoriasFalsa([falla] * 10)
    cliente, esperas = _simulador(falsa, reintentos=2)
    with caplog.at_level(logging.WARNING, logger="simulador"), cliente:
        respuesta = cliente.post("/simulacion/operaciones", json={"accion": "cambiar_rol", "actor_id": "admin-sim-2"})
        pendientes = cliente.get("/simulacion/pendientes").json()
    assert respuesta.status_code == estado_esperado
    cuerpo = respuesta.json()
    assert cuerpo["error"] == "auditorias_no_disponible" and cuerpo["simulacion"] is True
    assert cuerpo["destino"] == URL + "/auditorias" and cuerpo["causa"]
    assert cuerpo["negocio"]["aplicado"] is True and cuerpo["auditoria"]["entregada"] is False
    assert cuerpo["auditoria"]["pendiente"] is True and pendientes["durable"] is False
    assert len(falsa.recibidas) == 3 and len(esperas) == 2      # 1 + 2 reintentos, nunca infinito
    error = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(error) == 1 and error[0].destino == URL + "/auditorias" and error[0].causa
    assert "t-admin2" not in caplog.text                         # el token no se loggea


def test_pendientes_se_reentregan_con_el_mismo_evento():
    falsa = AuditoriasFalsa(["conexion"] * 4)
    cliente, _ = _simulador(falsa)
    with cliente:
        caida = cliente.post("/simulacion/operaciones", json={"accion": "eliminar", "actor_id": "admin-sim-1"})
        assert caida.status_code == 503
        recuperacion = cliente.post("/simulacion/pendientes/reintentar").json()
        otra_vez = cliente.post("/simulacion/pendientes/reintentar").json()
    assert recuperacion["resultados"][0]["entregado"] is True and recuperacion["pendientes_restantes"] == 0
    assert recuperacion["resultados"][0]["id_evento"] == caida.json()["auditoria"]["id_evento"]
    assert otra_vez["resultados"] == [] and len(falsa.guardados) == 1
    assert len({r.content for r in falsa.recibidas}) == 1


def test_actor_sin_credencial_no_puede_atribuirse_y_no_altera_negocio():
    falsa = AuditoriasFalsa()
    cliente, _ = _simulador(falsa)
    with cliente:
        antes = cliente.get("/simulacion/estado").json()["registros"]
        respuesta = cliente.post("/simulacion/operaciones", json={"accion": "crear", "actor_id": "intruso"})
        despues = cliente.get("/simulacion/estado").json()["registros"]
    assert respuesta.status_code == 422 and antes == despues and falsa.recibidas == []


def test_escenarios_reintento_identico_y_conflicto():
    cliente, _ = _simulador(AuditoriasFalsa(), modulo="productos")
    with cliente:
        identico = cliente.post("/simulacion/escenarios/reintento-identico").json()
        conflicto = cliente.post("/simulacion/escenarios/conflicto").json()
    assert (identico["primer_envio"], identico["segundo_envio"], identico["mismo_registro"]) == (201, 200, True)
    assert (conflicto["original"], conflicto["mismo_id_otros_datos"], conflicto["reintentado"]) == (201, 409, False)


def test_demo_produce_las_acciones_del_modulo():
    falsa = AuditoriasFalsa()
    cliente, _ = _simulador(falsa, modulo="prestamos")
    with cliente:
        demo = cliente.post("/simulacion/demo", json={"cantidad": 6}).json()
    assert {r["estado_http"] for r in demo["resultados"]} == {201}
    acciones = {json.loads(r.content)["accion"] for r in falsa.recibidas}
    assert acciones == {a.value for a in ACCIONES_POR_MODULO[Modulo.PRESTAMOS]}


@pytest.mark.parametrize("modulo", list(Modulo))
def test_dominio_genera_eventos_validos_y_deterministas(modulo):
    ids = iter(str(uuid4()) for _ in range(20))
    a, b = crear_negocio(modulo, 7, lambda: next(ids)), crear_negocio(modulo, 7)
    assert a.estado() == b.estado()   # misma semilla, mismos datos de partida
    for accion in sorted(ACCIONES_POR_MODULO[modulo], key=lambda x: x.value):
        actor = "encargado-sim-1"
        evento, negocio = a.operar(accion, actor)
        modelo = AuditoriaCreate.model_validate(evento)
        assert modelo.detalles["simulacion"] is True and negocio["simulacion"] is True
        if accion.value == "eliminar":
            assert "antes" in evento["detalles"] and evento["recurso_id"] not in a.registros
        if accion.value in {"aprobar", "devolver"}:
            assert evento["detalles"]["solicitante_id"] != actor and evento["detalles"]["productos_ids"]


def test_dominio_reglas_de_negocio():
    prestamos = crear_negocio(Modulo.PRESTAMOS)
    evento, _ = prestamos.operar("solicitar", "solicitante-sim-1")
    with pytest.raises(ErrorNegocio) as error:   # el solicitante no aprueba su propio préstamo
        prestamos.operar("aprobar", "solicitante-sim-1", evento["recurso_id"])
    assert error.value.estado == 409
    with pytest.raises(ErrorNegocio) as error:
        crear_negocio(Modulo.USUARIOS).operar("eliminar", "admin", "usuario-inexistente")
    assert error.value.estado == 404
    with pytest.raises(ErrorNegocio) as error:
        crear_negocio(Modulo.USUARIOS).operar("aprobar", "admin")
    assert error.value.estado == 422


def test_cliente_usa_espera_asincrona():
    cliente = ClienteAuditorias(_config())
    assert cliente._dormir is asyncio.sleep
    asyncio.run(cliente.cerrar())


# ------------------------------------------------ cadena simulador -> API real

class RepoMemoria:
    def __init__(self):
        self.eventos = {}

    def crear(self, evento):
        clave = (evento.modulo, evento.id_evento)
        if clave in self.eventos:
            existente = self.eventos[clave]
            if existente.model_dump(include=set(AuditoriaCreate.model_fields)) != evento.model_dump():
                raise ConflictoEvento
            return existente, False
        registro = AuditoriaEvento.model_validate({**evento.model_dump(), "id": uuid4(),
                                                   "registrada_en": "2026-12-12T00:00:00Z"})
        self.eventos[clave] = registro
        return registro, True


def test_cadena_simulador_api_con_tokens_del_emisor_de_prueba(tmp_path):
    emisor_tokens.paquete(tmp_path, 600)
    publica = (tmp_path / "publica.pem").read_text()
    tokens = json.loads((tmp_path / "tokens-prestamos.json").read_text())
    negativos = json.loads((tmp_path / "tokens-negativos.json").read_text())
    repo = RepoMemoria()
    api.dependency_overrides[get_repository] = lambda: repo
    try:
        with TestClient(api):
            autenticacion.configurar(VerificadorJWT(ConfiguracionJWT(
                "RS256", publica, emisor_tokens.EMISOR_SIMULADO, emisor_tokens.AUDIENCIA)))
            transporte = httpx.ASGITransport(app=api)
            config = ConfigSimulador(modulo=Modulo.PRESTAMOS, auditorias_url=URL, tokens=tokens)
            with TestClient(crear_app(config, transport=transporte)) as simulador:
                ok = simulador.post("/simulacion/operaciones", json={"accion": "aprobar", "actor_id": "encargado-sim-1"},
                                    headers={"X-Request-Id": "sim-prestamos-cadena-01"})
                identico = simulador.post("/simulacion/escenarios/reintento-identico").json()
            # El token simulado de otro módulo no puede registrar préstamos (suplantación de módulo).
            otro = ConfigSimulador(modulo=Modulo.PRESTAMOS, auditorias_url=URL,
                                   tokens={"encargado-sim-1": negativos["audiencia_incorrecta"]})
            with TestClient(crear_app(otro, transport=transporte)) as invalido:
                rechazo = invalido.post("/simulacion/operaciones", json={"accion": "aprobar", "actor_id": "encargado-sim-1"})
    finally:
        api.dependency_overrides.pop(get_repository, None)
        autenticacion.reiniciar()
    assert ok.status_code == 201, ok.text
    assert ok.headers["X-Request-Id"] == ok.json()["request_id"] == "sim-prestamos-cadena-01"
    assert (identico["primer_envio"], identico["segundo_envio"], identico["mismo_registro"]) == (201, 200, True)
    assert rechazo.status_code == 502 and rechazo.json()["auditoria"]["estado_http"] == 401
    assert len(repo.eventos) == 2

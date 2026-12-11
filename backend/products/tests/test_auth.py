import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import auth
import usuarios_client

TOKEN = "token-secreto-123"
ADMIN = {"id": "1", "nombre": "Ana", "apellido": "Pérez", "email": "ana@x.com", "rol": "Admin", "activo": True}


def _request(method="GET", cookie=None, authorization=None):
    headers = []
    if cookie is not None:
        headers.append((b"cookie", f"access_token={cookie}".encode()))
    if authorization is not None:
        headers.append((b"authorization", authorization.encode()))
    return Request({"type": "http", "method": method, "path": "/activos", "headers": headers})


@pytest.fixture
def usuarios(monkeypatch):
    """Simula /auth/validate: guarda el token recibido y regresa `respuesta`."""
    estado = {"respuesta": ADMIN, "token": None}

    def validar(token):
        estado["token"] = token
        if isinstance(estado["respuesta"], Exception):
            raise estado["respuesta"]
        return estado["respuesta"]

    monkeypatch.setattr(usuarios_client, "validar_token", validar)
    return estado


def _codigo(request):
    with pytest.raises(HTTPException) as exc:
        auth.usuario_actual(request)
    return exc.value.status_code


def test_sin_token_es_401(usuarios):
    assert _codigo(_request()) == 401
    assert usuarios["token"] is None  # ni siquiera se llama a Usuarios


@pytest.mark.parametrize(
    "cookie,authorization",
    [
        (f'"Bearer {TOKEN}"', None),
        (f"Bearer%20{TOKEN}", None),
        (None, f"Bearer {TOKEN}"),
        (None, TOKEN),
    ],
)
def test_lee_token_de_cookie_o_header(usuarios, cookie, authorization):
    usuario = auth.usuario_actual(_request(cookie=cookie, authorization=authorization))
    assert usuarios["token"] == TOKEN
    assert usuario.email == "ana@x.com"


def test_token_invalido_es_401(usuarios):
    usuarios["respuesta"] = None
    assert _codigo(_request(authorization=f"Bearer {TOKEN}")) == 401


def test_usuarios_caido_es_503(usuarios):
    usuarios["respuesta"] = usuarios_client.UsuariosNoDisponible("ConnectionRefusedError")
    assert _codigo(_request(authorization=f"Bearer {TOKEN}")) == 503


@pytest.mark.parametrize(
    "rol,metodo,esperado",
    [
        ("Admin", "DELETE", None),
        ("Mod", "PUT", None),
        ("Mod", "DELETE", 403),
        ("Usuario", "GET", None),
        ("Usuario", "POST", 403),
        ("RolDesconocido", "GET", 403),
    ],
)
def test_permisos_por_rol(usuarios, rol, metodo, esperado):
    usuarios["respuesta"] = {**ADMIN, "rol": rol}
    request = _request(method=metodo, authorization=f"Bearer {TOKEN}")
    if esperado is None:
        assert auth.usuario_actual(request).rol == rol
    else:
        assert _codigo(request) == esperado


def test_permisos_del_esquema_tienen_prioridad_sobre_el_rol(usuarios):
    usuarios["respuesta"] = {**ADMIN, "rol": "Usuario", "permisos": {"PRODUCTOS": ["get", "DELETE"]}}
    assert auth.usuario_actual(_request("DELETE", authorization=f"Bearer {TOKEN}"))
    # Admin pero sin PRODUCTOS en sus permisos -> no puede
    usuarios["respuesta"] = {**ADMIN, "permisos": {"PRESTAMOS": ["GET"]}}
    assert _codigo(_request("GET", authorization=f"Bearer {TOKEN}")) == 403


def test_usuario_inactivo_es_403(usuarios):
    usuarios["respuesta"] = {**ADMIN, "activo": False}
    assert _codigo(_request(authorization=f"Bearer {TOKEN}")) == 403


def test_rechazo_loguea_email_y_motivo_sin_token(usuarios, caplog):
    usuarios["respuesta"] = {**ADMIN, "rol": "Usuario"}
    with caplog.at_level(logging.WARNING):
        _codigo(_request("DELETE", authorization=f"Bearer {TOKEN}"))
    registro = caplog.records[-1]
    assert registro.levelno == logging.WARNING
    assert registro.email == "ana@x.com"
    assert registro.motivo == "sin_permiso"
    assert TOKEN not in json.dumps({k: str(v) for k, v in registro.__dict__.items()})


# --- usuarios_client contra un servidor HTTP falso ----------------------------


class _FakeUsers(BaseHTTPRequestHandler):
    respuesta = (200, ADMIN)
    cookie_recibida = None

    def do_GET(self):
        type(self).cookie_recibida = self.headers.get("Cookie")
        codigo, cuerpo = type(self).respuesta
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(cuerpo).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def servidor(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _FakeUsers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(usuarios_client, "USERS_SERVICE_URL", f"http://127.0.0.1:{server.server_port}")
    yield _FakeUsers
    server.shutdown()


def test_cliente_manda_la_cookie_como_la_espera_usuarios(servidor):
    servidor.respuesta = (200, ADMIN)
    assert usuarios_client.validar_token(TOKEN)["email"] == "ana@x.com"
    assert servidor.cookie_recibida == f'access_token="Bearer {TOKEN}"'


def test_cliente_401_regresa_none(servidor):
    servidor.respuesta = (401, {"detail": "Could not validate credentials"})
    assert usuarios_client.validar_token(TOKEN) is None


def test_cliente_500_es_no_disponible(servidor):
    servidor.respuesta = (500, {"detail": "boom"})
    with pytest.raises(usuarios_client.UsuariosNoDisponible):
        usuarios_client.validar_token(TOKEN)


def test_cliente_sin_servidor_es_no_disponible(monkeypatch):
    monkeypatch.setattr(usuarios_client, "USERS_SERVICE_URL", "http://127.0.0.1:1")
    with pytest.raises(usuarios_client.UsuariosNoDisponible):
        usuarios_client.validar_token(TOKEN)


def test_patch_se_permite_con_permiso_put_del_esquema(usuarios):
    # El esquema de Usuarios lista POST, PUT, DELETE y GET (sin PATCH): con PUT
    # también se puede cambiar el estado del activo.
    usuarios["respuesta"] = {**ADMIN, "permisos": {"PRODUCTOS": ["POST", "PUT", "DELETE", "GET"]}}
    assert auth.usuario_actual(_request("PATCH", authorization=f"Bearer {TOKEN}"))
    usuarios["respuesta"] = {**ADMIN, "permisos": {"PRODUCTOS": ["GET"]}}
    assert _codigo(_request("PATCH", authorization=f"Bearer {TOKEN}")) == 403

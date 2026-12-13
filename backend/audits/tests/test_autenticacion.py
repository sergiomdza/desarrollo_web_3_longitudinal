"""Verificación JWT real de la API (sin dependency_overrides de identidad).

Claves generadas en memoria por prueba; ningún secreto se guarda en el repositorio.
"""

import json
import logging
import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import autenticacion
from app.autenticacion import ConfiguracionInvalida, ConfiguracionJWT, VerificadorJWT, cargar_configuracion
from app.main import app
from app.models import AuditoriaEvento, PaginaAuditorias
from app.repository import AuditoriasRepository
from app.routers.auditorias import get_repository

EMISOR, AUDIENCIA = "urn:pruebas:emisor", "auditorias"


def _pem_privada(clave):
    return clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()).decode()


def _pem_publica(clave):
    return clave.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo).decode()


@pytest.fixture(scope="module")
def claves():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def firmar(claves):
    def firmar(sub="actor-1", permisos=("AUDITORIAS:POST",), modulos=("productos",), clave=None,
               algoritmo="RS256", **cambios):
        ahora = int(time.time())
        claims = {"iss": EMISOR, "aud": AUDIENCIA, "sub": sub, "iat": ahora, "exp": ahora + 600,
                  "permisos": permisos if isinstance(permisos, str) else list(permisos),
                  "modulos": list(modulos), **cambios}
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, clave if clave is not None else _pem_privada(claves), algorithm=algoritmo)
    return firmar


@pytest.fixture
def repo():
    repo = Mock(spec=AuditoriasRepository)
    app.dependency_overrides[get_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(get_repository, None)


@pytest.fixture
def api(claves, repo):
    with TestClient(app) as cliente:
        # Tras el arranque (que lee el entorno) se fija el verificador de la prueba.
        autenticacion.configurar(VerificadorJWT(ConfiguracionJWT("RS256", _pem_publica(claves), EMISOR, AUDIENCIA)))
        yield cliente
    autenticacion.reiniciar()


def _registrado(evento):
    return AuditoriaEvento.model_validate({**evento, "id": str(uuid4()), "registrada_en": "2026-12-12T00:00:00Z"})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_token_valido_registra_con_actor_del_sub(api, repo, evento, firmar):
    repo.crear.return_value = (_registrado(evento), True)
    response = api.post("/auditorias", json=evento, headers=_bearer(firmar()))
    assert response.status_code == 201
    repo.crear.assert_called_once()


def test_get_exige_permiso_get(api, repo, firmar):
    repo.listar.return_value = PaginaAuditorias(items=[], total=0, limit=50, offset=0)
    assert api.get("/auditorias", headers=_bearer(firmar(permisos=["AUDITORIAS:GET"], modulos=[]))).status_code == 200
    assert api.get("/auditorias?modulo=usuarios&actor_id=x&accion=crear",
                   headers=_bearer(firmar(permisos=["AUDITORIAS:GET"]))).status_code == 200
    solo_post = _bearer(firmar())
    assert api.get("/auditorias", headers=solo_post).status_code == 403
    assert api.get(f"/auditorias/{uuid4()}", headers=solo_post).status_code == 403
    assert repo.listar.call_count == 2


@pytest.mark.parametrize("caso", [
    "expirado", "audiencia", "emisor", "firma_ajena", "alg_none", "confusion_hs256",
    "sin_iat", "sin_sub", "vida_excesiva", "iat_futuro", "sub_vacio", "permisos_texto", "basura",
])
def test_tokens_invalidos_401(api, repo, evento, firmar, claves, caso):
    ahora = int(time.time())
    tokens = {
        "expirado": lambda: firmar(iat=ahora - 7200, exp=ahora - 3600),
        "audiencia": lambda: firmar(aud="prestamos"),
        "emisor": lambda: firmar(iss="urn:otro"),
        "firma_ajena": lambda: firmar(clave=_pem_privada(rsa.generate_private_key(public_exponent=65537, key_size=2048))),
        "alg_none": lambda: jwt.encode({"iss": EMISOR, "aud": AUDIENCIA, "sub": "actor-1", "iat": ahora,
                                        "exp": ahora + 60, "permisos": ["AUDITORIAS:POST"], "modulos": ["productos"]},
                                       None, algorithm="none"),
        # Confusión de algoritmo: firmar HS256 usando la clave PÚBLICA como secreto.
        "confusion_hs256": lambda: _hs256_con_publica(_pem_publica(claves), ahora),
        "sin_iat": lambda: firmar(iat=None),
        "sin_sub": lambda: firmar(sub=None),
        "vida_excesiva": lambda: firmar(exp=ahora + 200000),
        "iat_futuro": lambda: firmar(iat=ahora + 3600, exp=ahora + 4000),
        "sub_vacio": lambda: firmar(sub=" "),
        "permisos_texto": lambda: firmar(permisos="AUDITORIAS:POST"),
        "basura": lambda: "no-es-un-jwt",
    }
    response = api.post("/auditorias", json=evento, headers=_bearer(tokens[caso]()))
    assert response.status_code == 401, response.text
    assert response.headers["WWW-Authenticate"].startswith("Bearer")
    repo.crear.assert_not_called()


def _hs256_con_publica(publica, ahora):
    import base64
    import hashlib
    import hmac

    def b64(datos):
        return base64.urlsafe_b64encode(datos).rstrip(b"=")
    cabecera = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    cuerpo = b64(json.dumps({"iss": EMISOR, "aud": AUDIENCIA, "sub": "actor-1", "iat": ahora, "exp": ahora + 60,
                             "permisos": ["AUDITORIAS:POST"], "modulos": ["productos"]}).encode())
    firma = b64(hmac.new(publica.encode(), cabecera + b"." + cuerpo, hashlib.sha256).digest())
    return (cabecera + b"." + cuerpo + b"." + firma).decode()


def test_no_suplanta_actor_ni_modulo_con_token_real(api, repo, evento, firmar):
    assert api.post("/auditorias", json=evento, headers=_bearer(firmar(sub="otro-actor"))).status_code == 403
    assert api.post("/auditorias", json={**evento, "modulo": "usuarios"},
                    headers=_bearer(firmar(modulos=["productos"]))).status_code == 403
    # Módulos o permisos desconocidos en el token no amplían privilegios.
    assert api.post("/auditorias", json=evento,
                    headers=_bearer(firmar(permisos=["AUDITORIAS:*", "ADMIN"]))).status_code == 403
    assert api.post("/auditorias", json=evento, headers=_bearer(firmar(modulos=["todos"]))).status_code == 403
    repo.crear.assert_not_called()


def test_permisos_en_body_o_headers_no_se_aceptan(api, repo, evento, firmar):
    token = firmar(permisos=[])
    # La identidad se evalúa antes que el cuerpo: permisos declarados en el body no otorgan nada.
    assert api.post("/auditorias", json={**evento, "permisos": ["AUDITORIAS:POST"]},
                    headers=_bearer(token)).status_code == 403
    assert api.post("/auditorias", json=evento,
                    headers={**_bearer(token), "X-Permissions": "AUDITORIAS:POST"}).status_code == 403
    assert api.post("/auditorias", json=evento, cookies={"access_token": f"Bearer {firmar()}"}).status_code == 401
    assert api.post("/auditorias", json=evento, headers={"Authorization": f"Basic {firmar()}"}).status_code == 401
    repo.crear.assert_not_called()


def test_rechazo_se_loggea_sin_token(api, repo, evento, firmar, caplog):
    token = firmar(aud="otra")
    with caplog.at_level(logging.WARNING, logger="app"):
        api.post("/auditorias", json=evento, headers=_bearer(token))
    rechazos = [r for r in caplog.records if r.getMessage() == "Token rechazado"]
    assert rechazos and rechazos[0].motivo == "audiencia_incorrecta"
    assert token not in caplog.text


def test_sin_configuracion_falla_cerrado_503(repo, evento, firmar):
    with TestClient(app) as cliente:
        autenticacion.configurar(None, "sin_configuracion")
        assert cliente.post("/auditorias", json=evento, headers=_bearer(firmar())).status_code == 503
        assert cliente.post("/auditorias", json=evento).status_code == 401
    autenticacion.reiniciar()
    repo.crear.assert_not_called()


def test_hs256_compatible_con_secreto_compartido(repo, evento):
    secreto = "s" * 40   # solo de prueba
    verificador = VerificadorJWT(ConfiguracionJWT("HS256", secreto, EMISOR, AUDIENCIA))
    ahora = int(time.time())
    token = jwt.encode({"iss": EMISOR, "aud": AUDIENCIA, "sub": "actor-1", "iat": ahora, "exp": ahora + 60,
                        "permisos": ["AUDITORIAS:GET"]}, secreto, algorithm="HS256")
    principal = verificador.verificar(token)
    assert principal.actor_id == "actor-1" and principal.permisos == {"AUDITORIAS:GET"} and not principal.modulos


def test_hs256_configurado_rechaza_token_rs256(firmar):
    verificador = VerificadorJWT(ConfiguracionJWT("HS256", "s" * 40, EMISOR, AUDIENCIA))
    with pytest.raises(Exception) as error:
        verificador.verificar(firmar())   # RS256 válido en sí, pero no es el algoritmo configurado
    assert getattr(error.value, "status_code", None) == 401


def _env(claves, **cambios):
    base = {"AUDITS_JWT_ALGORITHM": "RS256", "AUDITS_JWT_ISSUER": EMISOR, "AUDITS_JWT_AUDIENCE": AUDIENCIA,
            "AUDITS_JWT_PUBLIC_KEY": _pem_publica(claves)}
    return {k: v for k, v in {**base, **cambios}.items() if v is not None}


def test_configuracion_desde_entorno(claves, tmp_path):
    assert cargar_configuracion({}) is None
    assert cargar_configuracion({"OTRA": "x"}) is None
    configuracion = cargar_configuracion(_env(claves, AUDITS_JWT_LEEWAY_S="5"))
    assert configuracion.algoritmo == "RS256" and configuracion.margen_s == 5
    archivo = tmp_path / "publica.pem"
    archivo.write_text(_pem_publica(claves))
    assert cargar_configuracion(_env(claves, AUDITS_JWT_PUBLIC_KEY=None, AUDITS_JWT_PUBLIC_KEY_FILE=str(archivo)))


@pytest.mark.parametrize("cambios", [
    {"AUDITS_JWT_ALGORITHM": "none"}, {"AUDITS_JWT_ALGORITHM": "RS512"}, {"AUDITS_JWT_ISSUER": None},
    {"AUDITS_JWT_AUDIENCE": ""}, {"AUDITS_JWT_PUBLIC_KEY": None},
    {"AUDITS_JWT_PUBLIC_KEY": "-----BEGIN PUBLIC KEY-----\nbasura\n-----END PUBLIC KEY-----"},
    {"AUDITS_JWT_PUBLIC_KEY": None, "AUDITS_JWT_PUBLIC_KEY_FILE": "/no/existe.pem"},
    {"AUDITS_JWT_ALGORITHM": "HS256", "AUDITS_JWT_SECRET": "corto"},
    {"AUDITS_JWT_LEEWAY_S": "999"}, {"AUDITS_JWT_MAX_TTL_S": "x"},
])
def test_configuracion_invalida_no_habilita_bypass(claves, cambios):
    with pytest.raises(ConfiguracionInvalida):
        cargar_configuracion(_env(claves, **cambios))


def test_configuracion_rechaza_clave_privada(claves):
    with pytest.raises(ConfiguracionInvalida, match="PÚBLICA"):
        cargar_configuracion(_env(claves, AUDITS_JWT_PUBLIC_KEY=_pem_privada(claves)))


def test_inicializacion_invalida_loggea_error_y_responde_503(monkeypatch, repo, evento, firmar, caplog):
    monkeypatch.setenv("AUDITS_JWT_ALGORITHM", "none")
    autenticacion.reiniciar()
    with caplog.at_level(logging.ERROR, logger="app"), TestClient(app) as cliente:
        assert cliente.post("/auditorias", json=evento, headers=_bearer(firmar())).status_code == 503
    autenticacion.reiniciar()
    assert any("Configuración de autenticación inválida" in r.getMessage() for r in caplog.records)

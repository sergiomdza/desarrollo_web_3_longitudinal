"""Valida la sesión con Usuarios sin compartir claves JWT entre equipos."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote
from urllib.request import Request as URLRequest, urlopen

from fastapi import HTTPException, Request

from app.logging_config import get_logger

logger = get_logger("app")


def usuario_autenticado(request: Request) -> str:
    authorization = request.headers.get("Authorization")
    if authorization is None:
        authorization = unquote(request.cookies.get("access_token", "")).strip(' "\'')
    partes = authorization.split() if authorization else []
    if len(partes) != 2 or partes[0].lower() != "bearer":
        raise HTTPException(401, "Se requiere una sesión Bearer válida", headers={"WWW-Authenticate": "Bearer"})

    # Usuarios recibe actualmente la sesión en cookie. Se acepta Bearer en esta
    # API para facilitar las llamadas entre backends y se adapta aquí su envío.
    validacion = URLRequest(
        os.getenv("USERS_VALIDATE_URL", "http://users-service:8000/auth/validate"),
        headers={"Cookie": "access_token=" + quote("Bearer " + partes[1], safe="")},
    )
    try:
        with urlopen(validacion, timeout=5) as respuesta:
            usuario = json.load(respuesta)
    except HTTPError as exc:
        exc.close()
        if exc.code in (401, 403):
            logger.warning("Sesión rechazada por Usuarios", extra={"status_code": exc.code})
            raise HTTPException(exc.code, "La sesión no es válida o no tiene acceso") from None
        logger.error("Error al validar sesión con Usuarios", extra={"status_code": 503})
        raise HTTPException(503, "No fue posible validar la sesión con Usuarios") from None
    except (URLError, TimeoutError, OSError, ValueError):
        logger.error("No fue posible validar sesión con Usuarios", extra={"status_code": 503})
        raise HTTPException(503, "No fue posible validar la sesión con Usuarios") from None

    if not isinstance(usuario, dict) or not isinstance(usuario.get("id"), str) or not usuario["id"].strip() or len(usuario["id"].strip()) > 200:
        raise HTTPException(503, "Usuarios devolvió una identidad inválida")
    if usuario.get("activo") is not True:
        raise HTTPException(403, "El usuario no está activo")
    return usuario["id"].strip()

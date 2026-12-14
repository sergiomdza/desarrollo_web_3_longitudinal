"""Autenticación con el token que emite Usuarios & Autenticación.

- `token_requerido`: solo exige que venga un token. Lo usan las estadísticas, que lo
  reenvían a Préstamos y Categorías; son ellos quienes lo validan.
- `puede_escribir` / `puede_eliminar`: validan el token contra Usuarios y revisan el rol.

El token nunca se escribe en los logs.
"""

import logging
import urllib.parse
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer

import dependencias

logger = logging.getLogger("reportes.auth")


def _extraer_token(request: Request) -> str | None:
    """Acepta la cookie access_token (la que pone Usuarios) o Authorization: Bearer."""
    for crudo in (request.cookies.get("access_token"), request.headers.get("authorization")):
        if crudo:
            partes = urllib.parse.unquote(crudo).strip(" \"'").split()
            if len(partes) == 2 and partes[0].lower() == "bearer":
                return partes[1]
    return None


# Solo documenta en el contrato OpenAPI que la ruta pide un token; lo lee _extraer_token.
_esquema = HTTPBearer(auto_error=False, description="Token emitido por Usuarios & Autenticación")


def token_requerido(request: Request, _=Depends(_esquema)) -> str:
    token = _extraer_token(request)
    if token is None:
        logger.warning("Petición sin token", extra={"status_code": 401})
        raise HTTPException(401, "No autenticado", headers={"WWW-Authenticate": "Bearer"})
    return token


Token = Annotated[str, Depends(token_requerido)]


def _requiere_rol(*roles: str):
    def dependencia(token: Token) -> dict:
        usuario = dependencias.validar_token(token)
        if not usuario.get("activo", False) or usuario.get("rol") not in roles:
            logger.warning(
                "Permiso insuficiente",
                extra={"status_code": 403, "usuario_id": usuario.get("id"), "rol": usuario.get("rol")},
            )
            raise HTTPException(403, "No tienes permiso para esta operación")
        return usuario

    return dependencia


puede_escribir = _requiere_rol("Admin", "Mod")
puede_eliminar = _requiere_rol("Admin")

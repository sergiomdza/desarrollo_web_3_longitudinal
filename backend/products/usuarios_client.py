"""Cliente HTTP mínimo hacia el servicio de Usuarios (Equipo 5).

Solo hace una cosa: preguntarle a Usuarios si un token es válido, con
GET {USERS_SERVICE_URL}/auth/validate.

Si después se reemplaza por otro cliente, basta con que siga exponiendo
`validar_token(token)` y la excepción `UsuariosNoDisponible` con el mismo
comportamiento; auth.py no necesita cambiar.

Se usa la librería estándar (urllib) para no agregar dependencias.
"""

import json
import os
import urllib.error
import urllib.request
from typing import Any, Optional

from logging_config import request_id_actual

USERS_SERVICE_URL = os.environ.get("USERS_SERVICE_URL", "http://users-service:8000").rstrip("/")
USERS_TIMEOUT_SECONDS = float(os.environ.get("USERS_TIMEOUT_SECONDS", "3"))

# Códigos con los que Usuarios dice "este token no sirve".
_CODIGOS_TOKEN_INVALIDO = {400, 401, 403, 404, 422}


class UsuariosNoDisponible(Exception):
    """Usuarios no respondió, tardó demasiado o respondió con un error suyo (5xx)."""


def validar_token(token: str) -> Optional[dict[str, Any]]:
    """Valida el token contra Usuarios.

    - Token válido: regresa el JSON de Usuarios (id, nombre, apellido, email, rol, activo
      y, cuando lo implementen, permisos).
    - Token inválido o vencido: regresa None.
    - Usuarios caído, lento o con error 5xx: lanza UsuariosNoDisponible.
    """
    peticion = urllib.request.Request(
        f"{USERS_SERVICE_URL}/auth/validate",
        method="GET",
        headers={
            # Hoy Usuarios solo lee la cookie, con el valor "Bearer <token>".
            # Va entre comillas porque lleva un espacio.
            "Cookie": f'access_token="Bearer {token}"',
            # También lo mandamos en el header por si Usuarios lo empieza a leer de ahí.
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    request_id = request_id_actual()
    if request_id:
        peticion.add_header("X-Request-Id", request_id)
    try:
        with urllib.request.urlopen(peticion, timeout=USERS_TIMEOUT_SECONDS) as respuesta:
            cuerpo = respuesta.read()
    except urllib.error.HTTPError as exc:
        if exc.code in _CODIGOS_TOKEN_INVALIDO:
            return None
        raise UsuariosNoDisponible(f"Usuarios respondió {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UsuariosNoDisponible(type(exc).__name__) from None

    try:
        datos = json.loads(cuerpo)
    except ValueError:
        raise UsuariosNoDisponible("Usuarios respondió algo que no es JSON") from None
    if not isinstance(datos, dict) or not datos.get("email"):
        raise UsuariosNoDisponible("Respuesta de Usuarios sin email")
    return datos

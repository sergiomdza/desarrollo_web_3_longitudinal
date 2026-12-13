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
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Optional

from logging_config import request_id_actual
from metrics import registrar_llamada

USERS_SERVICE_URL = os.environ.get("USERS_SERVICE_URL", "http://users-service:8000").rstrip("/")
USERS_TIMEOUT_SECONDS = float(os.environ.get("USERS_TIMEOUT_SECONDS", "3"))
DESTINO = "usuarios"

# Códigos con los que Usuarios dice "este token no sirve".
_CODIGOS_TOKEN_INVALIDO = {400, 401, 403, 404, 422}


class UsuariosNoDisponible(Exception):
    """Usuarios no respondió, tardó demasiado o respondió con un error suyo (5xx).

    `motivo` (timeout, sin_conexion o respuesta_invalida) es el mismo valor que
    el label `resultado` de dependencia_llamadas_total y va en el log ERROR.
    """

    def __init__(self, detalle: str, motivo: str = "sin_conexion"):
        super().__init__(detalle)
        self.motivo = motivo


def validar_token(token: str) -> Optional[dict[str, Any]]:
    """Valida el token contra Usuarios y mide la llamada (ver _validar_token)."""
    inicio = time.perf_counter()
    resultado = "respuesta_invalida"
    try:
        datos = _validar_token(token)
        resultado = "ok" if datos is not None else "token_invalido"
        return datos
    except UsuariosNoDisponible as exc:
        resultado = exc.motivo
        raise
    finally:
        registrar_llamada(DESTINO, resultado, time.perf_counter() - inicio)


def _validar_token(token: str) -> Optional[dict[str, Any]]:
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
        raise UsuariosNoDisponible(f"Usuarios respondió {exc.code}", "respuesta_invalida") from None
    except urllib.error.URLError as exc:
        motivo = "timeout" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "sin_conexion"
        raise UsuariosNoDisponible(f"{type(exc.reason).__name__}: {exc.reason}", motivo) from None
    except (TimeoutError, socket.timeout):
        raise UsuariosNoDisponible(f"Usuarios no respondió en {USERS_TIMEOUT_SECONDS} s", "timeout") from None
    except OSError as exc:
        raise UsuariosNoDisponible(type(exc).__name__, "sin_conexion") from None

    try:
        datos = json.loads(cuerpo)
    except ValueError:
        raise UsuariosNoDisponible("Usuarios respondió algo que no es JSON", "respuesta_invalida") from None
    if not isinstance(datos, dict) or not datos.get("email"):
        raise UsuariosNoDisponible("Respuesta de Usuarios sin email", "respuesta_invalida")
    return datos

"""Autenticación y permisos del módulo de Productos.

Uso en un endpoint:

    from auth import UsuarioActual, usuario_actual

    @app.get("/activos")
    def list_activos(usuario: UsuarioActual = Depends(usuario_actual)):
        ...  # usuario.email sirve para la auditoría

Respuestas:
- 401: no hay token, o Usuarios dice que es inválido o está vencido.
- 403: el token es válido pero el usuario está inactivo o su rol no tiene permiso
       de PRODUCTOS para el método HTTP de la request.
- 503: Usuarios no responde.

Cada rechazo deja un log WARNING con el email (si se conoce) y el motivo. Si
Usuarios no responde, el log es ERROR con `destino` y `motivo` de la falla.
El token NUNCA se escribe en los logs.
"""

import logging
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import HTTPException, Request, status

import usuarios_client

logger = logging.getLogger("categorias_ubicaciones")

MODULO = "PRODUCTOS"
METODOS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

# Permisos por rol mientras Usuarios solo regresa el rol. En cuanto
# /auth/validate regrese "permisos": {"PRODUCTOS": [...]}, se usa eso y esta
# tabla deja de aplicar. Las llaves son los valores de `rol` que manda Usuarios.
PERMISOS_POR_ROL: dict[str, set[str]] = {
    "Admin": {"GET", "POST", "PUT", "PATCH", "DELETE"},
    "Mod": {"GET", "POST", "PUT", "PATCH"},
    "Usuario": {"GET"},
}


@dataclass(frozen=True)
class UsuarioActual:
    """Usuario autenticado de la request. García usa `email` en la auditoría."""

    id: str
    email: str
    nombre: str
    apellido: str
    rol: str
    permisos: frozenset[str] = field(default_factory=frozenset)


def _extraer_token(request: Request) -> Optional[str]:
    """Token de la cookie access_token o del header Authorization (en ese orden).

    Acepta "Bearer <token>" (con o sin comillas / codificado en URL) o el token solo.
    """
    for crudo in (request.cookies.get("access_token"), request.headers.get("authorization")):
        if not crudo:
            continue
        valor = urllib.parse.unquote(crudo).strip().strip("\"'").strip()
        partes = valor.split()
        if len(partes) == 2 and partes[0].lower() == "bearer":
            return partes[1]
        if len(partes) == 1:
            return partes[0]
    return None


def _permisos_productos(datos: dict[str, Any]) -> frozenset[str]:
    """Métodos permitidos en PRODUCTOS: de `permisos` si viene, si no, por rol."""
    permisos = datos.get("permisos")
    if isinstance(permisos, dict):
        metodos = {str(m).upper() for m in permisos.get(MODULO) or []}
        # El esquema solo lista POST, PUT, DELETE y GET: quien puede modificar
        # (PUT) también puede cambiar el estado con PATCH.
        if "PUT" in metodos:
            metodos.add("PATCH")
        return frozenset(metodos)
    return frozenset(PERMISOS_POR_ROL.get(str(datos.get("rol")), set()))


def _rechazar(
    request: Request, codigo: int, motivo: str, detalle: str, email: Optional[str] = None
) -> HTTPException:
    logger.warning(
        "Acceso rechazado",
        extra={
            "email": email,
            "motivo": motivo,
            "status_code": codigo,
            "method": request.method,
        },
    )
    headers = {"WWW-Authenticate": "Bearer"} if codigo == status.HTTP_401_UNAUTHORIZED else None
    return HTTPException(status_code=codigo, detail=detalle, headers=headers)


def usuario_actual(request: Request) -> UsuarioActual:
    """Dependencia de FastAPI: valida token y permiso, y regresa el usuario."""
    token = _extraer_token(request)
    if not token:
        raise _rechazar(request, 401, "sin_token", "No autenticado")

    try:
        datos = usuarios_client.validar_token(token)
    except usuarios_client.UsuariosNoDisponible as exc:
        # ERROR y no WARNING: no es culpa del cliente, falló una dependencia.
        # La causa y el servicio destino van en el mismo registro; el token nunca.
        logger.error(
            "Usuarios no disponible: acceso rechazado",
            extra={
                "status_code": 503,
                "method": request.method,
                "destino": usuarios_client.DESTINO,
                "motivo": getattr(exc, "motivo", "sin_conexion"),
                "error_detail": str(exc)[:300],
            },
        )
        # from None: el detalle ya quedó en el log; no se encadena el traceback
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="El servicio de usuarios no está disponible",
        ) from None

    if datos is None:
        raise _rechazar(request, 401, "token_invalido", "Token inválido o vencido")

    email = str(datos["email"])
    if datos.get("activo") is False:
        raise _rechazar(request, 403, "usuario_inactivo", "Usuario inactivo", email)

    permisos = _permisos_productos(datos)
    metodo = request.method.upper()
    if metodo == "HEAD":  # HEAD es un GET sin cuerpo
        metodo = "GET"
    if metodo not in METODOS or metodo not in permisos:
        raise _rechazar(
            request,
            403,
            "sin_permiso",
            f"Sin permiso de {MODULO} para {metodo}",
            email,
        )

    return UsuarioActual(
        id=str(datos.get("id", "")),
        email=email,
        nombre=str(datos.get("nombre", "")),
        apellido=str(datos.get("apellido", "")),
        rol=str(datos.get("rol", "")),
        permisos=permisos,
    )

"""Puntos de conexión para la autenticación y las pruebas de Auditorías.

El adaptador de Kevin debe verificar credenciales antes de asignar un Principal
al request.state.audits_principal. No se confía en permisos enviados en headers.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.models import Modulo


@dataclass(frozen=True)
class Principal:
    actor_id: str
    permisos: frozenset[str]
    modulos: frozenset[Modulo] = frozenset()


def get_principal(request: Request) -> Principal:
    principal = getattr(request.state, "audits_principal", None)
    if isinstance(principal, Principal):
        return principal
    if not request.headers.get("Authorization") and not request.cookies.get("access_token"):
        raise HTTPException(401, "Se requiere autenticación", headers={"WWW-Authenticate": "Bearer"})
    # Fallo cerrado: tener un token sin un verificador NO prueba una identidad.
    raise HTTPException(503, "El adaptador de autenticación todavía no está configurado")


def require_permission(permiso: str):
    def verificar(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if not principal.actor_id.strip() or len(principal.actor_id) > 200:
            raise HTTPException(403, "Identidad no válida")
        if permiso not in principal.permisos:
            raise HTTPException(403, "No tiene el permiso requerido")
        return principal
    return verificar


lectura = require_permission("AUDITORIAS:GET")
escritura = require_permission("AUDITORIAS:POST")
edicion_historica = require_permission("AUDITORIAS:PUT")
borrado_historico = require_permission("AUDITORIAS:DELETE")


def get_collection():
    from app.database import auditorias_collection
    return auditorias_collection

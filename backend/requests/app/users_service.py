import logging
import os
from pathlib import Path
from dataclasses import dataclass

import httpx
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status

from .logging_config import current_request_id


ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_PATH)

logger = logging.getLogger("requests-backend")

USERS_SERVICE_URL = os.getenv(
    "USERS_SERVICE_URL",
    "http://127.0.0.1:8001"
).rstrip("/")


@dataclass
class User:
    id: str
    nombre: str
    apellido: str
    email: str
    rol: str
    activo: bool


async def get_current_user(request: Request) -> User:
    access_token = request.cookies.get("access_token")

    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No se proporcionó una sesión autenticada."
        )

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{USERS_SERVICE_URL}/auth/validate",
                cookies={"access_token": access_token},
                headers={"X-Request-Id": current_request_id.get()}
            )

        if response.status_code == 401:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="La sesión no es válida o ha expirado."
            )

        if response.status_code == 403:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="El usuario no tiene acceso al servicio."
            )

        response.raise_for_status()
        data = response.json()

        user = User(
            id=data["id"],
            nombre=data["nombre"],
            apellido=data["apellido"],
            email=data["email"],
            rol=data["rol"],
            activo=data["activo"]
        )

        if not user.activo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="El usuario está desactivado."
            )

        return user

    except HTTPException:
        raise

    except httpx.RequestError:
        logger.exception(
            "Error al contactar al servicio de usuarios",
            extra={"event": "users_service_error"},
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible contactar al servicio de usuarios."
        )

    except (httpx.HTTPStatusError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="El servicio de usuarios devolvió una respuesta inválida."
        )


async def get_user_by_id(user_id: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{USERS_SERVICE_URL}/usuarios/{user_id}",
                headers={"X-Request-Id": current_request_id.get()}
            )

        if response.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El responsable indicado no existe."
            )

        response.raise_for_status()
        data = response.json()

        if not data.get("activo", False):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El responsable indicado está desactivado."
            )

        return data

    except HTTPException:
        raise

    except httpx.RequestError:
        logger.exception(
            "Error al contactar al servicio de usuarios",
            extra={"event": "users_service_error"},
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible consultar el servicio de usuarios."
        )

    except (httpx.HTTPStatusError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="El servicio de usuarios devolvió una respuesta inválida."
        )


def require_roles(*allowed_roles: str):
    async def role_dependency(
        user: User = Depends(get_current_user)
    ) -> User:
        if user.rol not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tienes permisos para realizar esta operación."
            )

        return user

    return role_dependency


require_admin = require_roles("Admin")
require_read_access = require_roles("Admin", "Mod", "Usuario")
require_create_access = require_roles("Admin", "Usuario")
require_moderation_access = require_roles("Admin", "Mod")
require_delete_access = require_roles("Admin")
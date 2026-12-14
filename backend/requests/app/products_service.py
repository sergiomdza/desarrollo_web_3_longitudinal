import logging
import os
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import HTTPException, status

from .logging_config import current_request_id


load_dotenv()

logger = logging.getLogger("requests-backend")

PRODUCTS_SERVICE_URL = os.getenv(
    "PRODUCTS_SERVICE_URL",
    "http://categorias-ubicaciones-service:8000"
).rstrip("/")


def change_product_state(id_activo: str, estado: str, access_token: str) -> None:
    try:
        response = httpx.patch(
            f"{PRODUCTS_SERVICE_URL}/activos/{quote(id_activo, safe='')}/estado",
            json={"estado": estado},
            cookies={"access_token": access_token},
            headers={"X-Request-Id": current_request_id.get()},
            timeout=10.0,
        )

    except httpx.RequestError:
        logger.exception(
            "Error al contactar al servicio de productos",
            extra={
                "event": "products_service_error",
                "id_activo": id_activo,
                "estado": estado,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No fue posible contactar al servicio de productos.",
        )

    if response.status_code == 200:
        return

    logger.log(
        logging.ERROR if response.status_code >= 500 else logging.WARNING,
        "El servicio de productos rechazo el cambio de estado",
        extra={
            "event": "product_state_rejected",
            "id_activo": id_activo,
            "estado": estado,
            "status_code": response.status_code,
        },
    )

    if response.status_code == 401:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="La sesión no es válida o ha expirado.",
        )

    if response.status_code == 403:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permiso para cambiar el estado de los activos.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El activo {id_activo} no existe.",
        )

    if response.status_code == 409:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El activo {id_activo} ya está {estado}.",
        )

    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="El servicio de productos devolvió una respuesta inválida.",
    )


def lend_products(id_activos: list[str], access_token: str) -> None:
    lent = []

    try:
        for id_activo in id_activos:
            change_product_state(id_activo, "prestado", access_token)
            lent.append(id_activo)

    except HTTPException:
        undo_lend(lent, access_token)
        raise


def undo_lend(id_activos: list[str], access_token: str) -> None:
    for id_activo in id_activos:
        try:
            change_product_state(id_activo, "libre", access_token)

        except HTTPException:
            logger.error(
                "No se pudo regresar el activo a libre",
                extra={
                    "event": "product_undo_failed",
                    "id_activo": id_activo,
                },
            )


def release_products(id_activos: list[str], access_token: str) -> None:
    for id_activo in id_activos:
        try:
            change_product_state(id_activo, "libre", access_token)

        except HTTPException as error:
            if error.status_code != status.HTTP_409_CONFLICT:
                raise

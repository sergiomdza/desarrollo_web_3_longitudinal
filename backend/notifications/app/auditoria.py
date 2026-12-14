import logging
import secrets
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException, status


logger = logging.getLogger("notificaciones")


async def registrar_auditoria(
    client: httpx.AsyncClient,
    accion: str,
    usuario: str = "notificaciones-api",
) -> None:
    auditoria = {
        "id": secrets.randbelow((1 << 63) - 1) + 1,
        "nombre": accion,
        "usuario": usuario,
        "fecha": datetime.now(timezone.utc).isoformat(),
    }

    try:
        response = await client.post("/auditorias", json=auditoria)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error(
            "No se pudo registrar la auditoría",
            exc_info=exc,
            extra={
                "accion_auditada": accion,
                "status_code": status.HTTP_503_SERVICE_UNAVAILABLE,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="El servicio de auditorías no está disponible.",
        ) from exc

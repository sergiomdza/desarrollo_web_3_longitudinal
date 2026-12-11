import logging
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from ..models.request import (
    Requests,
    RequestCreate,
    ApprovalDecision,
    ApprovalState,
    RequestStatus,
)

from ..database import requests_collection

from ..users_service import (
    User,
    get_user,
    require_permission,
)


router = APIRouter()

logger = logging.getLogger("requests-backend")

def to_object_id(id: str) -> ObjectId:
    """Convierte el ID recibido en un ObjectId de MongoDB."""

    try:
        return ObjectId(id)

    except (InvalidId, TypeError):
        logger.warning(
            "Se intento consultar una solicitud con un ID invalido",
            extra={
                "event": "request_not_found",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No existe una solicitud con ese ID",
        )


def validate_responsible(user_id: int):
    """Comprueba que el responsable exista y pueda aprobar."""

    responsible = get_user(user_id)

    if responsible is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El responsable indicado no existe",
        )

    if "request.approve" not in responsible.permissions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El usuario indicado no tiene permiso para aprobar",
        )

    return responsible


def validate_assigned_responsible(
    request_document: dict,
    user: User,
):
    """Comprueba que el usuario sea el responsable asignado."""

    is_admin = "request.admin" in user.permissions

    is_responsible = (
        request_document["id_responsable"] == user.id
    )

    if not is_responsible and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No eres el responsable de esta solicitud",
        )

@router.get(
    "/requests",
    response_model=list[Requests],
    status_code=status.HTTP_200_OK,
    responses={
        500: {"description": "Incumplimiento con el modelo Pydantic"},
        503: {"description": "No hay conexión con la base de datos"},
    },
)
def get_requests(
    user: User = Depends(
        require_permission("request.read")
    ),
):
    try:
        documents = list(requests_collection.find({}))

    except PyMongoError:
        logger.exception(
            "Error al consultar las solicitudes en MongoDB",
            extra={
                "event": "mongodb_error",
                "operation": "get_requests",
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo conectar con la base de datos",
        )

    try:
        return [
            Requests(**document)
            for document in documents
        ]

    except ValidationError:
        logger.exception(
            "Los datos obtenidos de MongoDB no cumplen con el modelo",
            extra={
                "event": "data_validation_error",
                "operation": "get_requests",
            },
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Incumplimiento con el modelo Pydantic",
        )

@router.get(
    "/requests/{id}",
    response_model=Requests,
    status_code=status.HTTP_200_OK,
    responses={
        404: {"description": "No existe una solicitud con ese ID"},
        500: {"description": "Incumplimiento con el modelo Pydantic"},
        503: {"description": "No hay conexión con la base de datos"},
    },
)
def get_request_by_id(
    id: str,
    user: User = Depends(
        require_permission("request.read")
    ),
):
    try:
        document = requests_collection.find_one(
            {"_id": to_object_id(id)}
        )

    except PyMongoError:
        logger.exception(
            "Error al consultar una solicitud en MongoDB",
            extra={
                "event": "mongodb_error",
                "operation": "get_request_by_id",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo conectar con la base de datos",
        )

    if document is None:
        logger.warning(
            "No se encontro la solicitud solicitada",
            extra={
                "event": "request_not_found",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No existe una solicitud con ese ID",
        )

    try:
        return Requests(**document)

    except ValidationError:
        logger.exception(
            "La solicitud obtenida no cumple con el modelo",
            extra={
                "event": "data_validation_error",
                "operation": "get_request_by_id",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Incumplimiento con el modelo Pydantic",
        )

@router.post(
    "/requests",
    response_model=Requests,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "Responsable inválido"},
        500: {"description": "Incumplimiento con el modelo Pydantic"},
        503: {"description": "No hay conexión con la base de datos"},
    },
)
def create_request(
    new_request: RequestCreate,
    user: User = Depends(
        require_permission("request.create")
    ),
):
    validate_responsible(new_request.id_responsable)

    request_dict = {
        "id_solicitante": user.id,
        "id_responsable": new_request.id_responsable,
        "id_activos": new_request.id_activos,
        "approval": ApprovalState.PENDING.value,
        "status": RequestStatus.REQUESTED.value,
        "receive_date": new_request.receive_date,
        "return_date": new_request.return_date,
        "created_at": datetime.now(timezone.utc),
        "reviewed_at": None,
        "completed_at": None,
    }

    try:
        result = requests_collection.insert_one(request_dict)

        created_document = requests_collection.find_one(
            {"_id": result.inserted_id}
        )

    except PyMongoError:
        logger.exception(
            "Error al crear una solicitud en MongoDB",
            extra={
                "event": "mongodb_error",
                "operation": "create_request",
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo conectar con la base de datos",
        )

    try:
        created_request = Requests(**created_document)

    except ValidationError:
        logger.exception(
            "La solicitud guardada no cumple con el modelo",
            extra={
                "event": "data_validation_error",
                "operation": "create_request",
            },
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Incumplimiento con el modelo Pydantic",
        )

    logger.info(
        "Solicitud creada correctamente",
        extra={
            "event": "request_created",
            "request_id": str(result.inserted_id),
            "user_id": user.id,
        },
    )

    return created_request


@router.put(
    "/requests/{id}/approval",
    response_model=Requests,
    status_code=status.HTTP_200_OK,
)
def decide_request(
    id: str,
    decision_data: ApprovalDecision,
    user: User = Depends(
        require_permission("request.approve")
    ),
):
    mongo_id = to_object_id(id)

    try:
        original = requests_collection.find_one(
            {"_id": mongo_id}
        )

        if original is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No existe una solicitud con ese ID",
            )

        validate_assigned_responsible(original, user)

        if original["approval"] != ApprovalState.PENDING.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Esta solicitud ya fue revisada",
            )

        if decision_data.decision not in (
            ApprovalState.APPROVED,
            ApprovalState.DENIED,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La decisión debe ser Approved o Denied",
            )

        now = datetime.now(timezone.utc)

        if decision_data.decision == ApprovalState.APPROVED:
            new_status = RequestStatus.LENDED.value
        else:
            new_status = RequestStatus.COMPLETED.value

        updated = requests_collection.find_one_and_update(
            {
                "_id": mongo_id,
                "approval": ApprovalState.PENDING.value,
                "status": RequestStatus.REQUESTED.value,
            },
            {
                "$set": {
                    "approval": decision_data.decision.value,
                    "status": new_status,
                    "reviewed_at": now,
                    "completed_at": (
                        now
                        if decision_data.decision == ApprovalState.DENIED
                        else None
                    ),
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    except PyMongoError:
        logger.exception(
            "Error al revisar una solicitud en MongoDB",
            extra={
                "event": "mongodb_error",
                "operation": "decide_request",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo actualizar la solicitud",
        )

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La solicitud ya fue modificada o revisada",
        )

    logger.info(
        "Solicitud revisada correctamente",
        extra={
            "event": "request_reviewed",
            "request_id": id,
            "reviewed_by": user.id,
            "approval": decision_data.decision.value,
        },
    )

    return Requests(**updated)


@router.put(
    "/requests/{id}/complete",
    response_model=Requests,
    status_code=status.HTTP_200_OK,
)
def complete_request(
    id: str,
    user: User = Depends(
        require_permission("request.complete")
    ),
):
    mongo_id = to_object_id(id)

    try:
        original = requests_collection.find_one(
            {"_id": mongo_id}
        )

        if original is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No existe una solicitud con ese ID",
            )

        validate_assigned_responsible(original, user)

        if (
            original["approval"] != ApprovalState.APPROVED.value
            or original["status"] != RequestStatus.LENDED.value
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="El préstamo no está pendiente de devolución",
            )

        now = datetime.now(timezone.utc)

        updated = requests_collection.find_one_and_update(
            {
                "_id": mongo_id,
                "approval": ApprovalState.APPROVED.value,
                "status": RequestStatus.LENDED.value,
            },
            {
                "$set": {
                    "status": RequestStatus.COMPLETED.value,
                    "completed_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    except PyMongoError:
        logger.exception(
            "Error al completar un préstamo en MongoDB",
            extra={
                "event": "mongodb_error",
                "operation": "complete_request",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo completar el préstamo",
        )

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El préstamo ya fue modificado",
        )

    logger.info(
        "Préstamo completado correctamente",
        extra={
            "event": "request_completed",
            "request_id": id,
            "completed_by": user.id,
        },
    )

    return Requests(**updated)


@router.delete(
    "/requests/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "Solicitud no encontrada"},
        409: {"description": "La solicitud no está pendiente"},
        503: {"description": "No hay conexión con la base de datos"},
    },
)
def delete_request(
    id: str,
    user: User = Depends(
        require_permission("request.delete")
    ),
):
    mongo_id = to_object_id(id)

    try:
        original = requests_collection.find_one(
            {"_id": mongo_id}
        )

        if original is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El request con ese ID no existe",
            )

        is_admin = "request.admin" in user.permissions

        is_requester = (
            original.get("id_solicitante") == user.id
        )

        if not is_requester and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo el solicitante o un administrador "
                       "puede eliminar esta solicitud",
            )

        if original["approval"] != ApprovalState.PENDING.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Solo se pueden eliminar solicitudes pendientes",
            )

        result = requests_collection.delete_one(
            {
                "_id": mongo_id,
                "approval": ApprovalState.PENDING.value,
            }
        )

    except PyMongoError:
        logger.exception(
            "Error al eliminar una solicitud en MongoDB",
            extra={
                "event": "mongodb_error",
                "operation": "delete_request",
                "request_id": id,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo conectar con la base de datos",
        )

    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La solicitud ya fue modificada",
        )

    logger.info(
        "Solicitud eliminada correctamente",
        extra={
            "event": "request_deleted",
            "request_id": id,
            "deleted_by": user.id,
        },
    )

    return None

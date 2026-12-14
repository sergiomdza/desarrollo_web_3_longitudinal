"""Compatibilidad explícita con el CRUD de los proyectos anteriores.

No modifica ni elimina eventos v2, aunque se intente reutilizar una ruta.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.errors import DuplicateKeyError

from app.dependencies import (
    Principal, borrado_historico, edicion_historica, escritura, get_collection, lectura,
)
from app.disponibilidad import exigir_mongo_disponible
from app.logging_config import get_logger
from app.models import Auditoria, AuditoriaUpdate

router = APIRouter(
    prefix="/legacy/auditorias", tags=["CRUD histórico"], deprecated=True,
    dependencies=[Depends(exigir_mongo_disponible)],
)
logger = get_logger("app")


def filtro_legacy(id=None):
    filtro = {"version_esquema": {"$exists": False}, "id": {"$type": "int"}}
    if id is not None:
        filtro["id"] = id
    return filtro


@router.get("", response_model=list[Auditoria])
def listar(
    principal: Annotated[Principal, Depends(lectura)],
    collection=Depends(get_collection),
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    return list(collection.find(filtro_legacy(), {"_id": 0}).sort("id", 1).skip(offset).limit(limit))


@router.get("/{id}", response_model=Auditoria)
def obtener(id: int, principal: Annotated[Principal, Depends(lectura)], collection=Depends(get_collection)):
    documento = collection.find_one(filtro_legacy(id), {"_id": 0})
    if documento is None:
        raise HTTPException(404, "Auditoría histórica no encontrada")
    return documento


@router.post("", response_model=Auditoria, status_code=201)
def crear(auditoria: Auditoria, principal: Annotated[Principal, Depends(escritura)], collection=Depends(get_collection)):
    if auditoria.usuario != principal.actor_id:
        raise HTTPException(403, "El usuario no corresponde a la identidad autorizada")
    try:
        collection.insert_one(auditoria.model_dump())
    except DuplicateKeyError:
        raise HTTPException(409, "Ya existe una auditoría con ese ID") from None
    logger.info("Auditoría histórica creada", extra={"auditoria_id": auditoria.id})
    return auditoria


@router.put("/{id}", response_model=Auditoria)
def actualizar(id: int, auditoria: AuditoriaUpdate, principal: Annotated[Principal, Depends(edicion_historica)], collection=Depends(get_collection)):
    datos = auditoria.model_dump(exclude_unset=True)
    # Consulta filtrada: ni IDs UUID ni eventos v2 entran a este CRUD.
    if datos:
        documento = collection.find_one_and_update(filtro_legacy(id), {"$set": datos}, return_document=True, projection={"_id": 0})
    else:
        documento = collection.find_one(filtro_legacy(id), {"_id": 0})
    if documento is None:
        raise HTTPException(404, "Auditoría histórica no encontrada")
    logger.info("Auditoría histórica actualizada", extra={"auditoria_id": id, "campos": list(datos)})
    return documento


@router.delete("/{id}")
def eliminar(id: int, principal: Annotated[Principal, Depends(borrado_historico)], collection=Depends(get_collection)):
    if collection.delete_one(filtro_legacy(id)).deleted_count == 0:
        raise HTTPException(404, "Auditoría histórica no encontrada")
    logger.info("Auditoría histórica eliminada", extra={"auditoria_id": id})
    return {"message": "Auditoría eliminada correctamente"}

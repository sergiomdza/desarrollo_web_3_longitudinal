from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app import observabilidad
from app.dependencies import Principal, escritura, get_collection, lectura
from app.disponibilidad import exigir_mongo_disponible
from app.logging_config import get_logger
from app.models import (
    ACCIONES_POR_MODULO, Accion, AuditoriaCreate, AuditoriaEvento,
    Modulo, PaginaAuditorias, Texto,
)
from app.repository import AuditoriasRepository, AuditoriaNoEncontrada, ConflictoEvento

# Emiliano: falla rápida (503) sin ocupar hilos mientras MongoDB no responde (app.disponibilidad).
router = APIRouter(
    prefix="/auditorias", tags=["Eventos de auditoría"],
    dependencies=[Depends(exigir_mongo_disponible)],
)
logger = get_logger("app")


def get_repository(collection=Depends(get_collection)) -> AuditoriasRepository:
    return AuditoriasRepository(collection)


@router.post("", response_model=AuditoriaEvento, status_code=201, responses={
    200: {"model": AuditoriaEvento, "description": "Evento ya registrado"},
    401: {"description": "Sin autenticación"}, 403: {"description": "Sin permiso o identidad incompatible"},
    409: {"description": "ID de evento reutilizado con otros datos"},
    503: {"description": "Persistencia o autenticación no disponible"},
})
def crear_auditoria(
    evento: AuditoriaCreate,
    response: Response,
    principal: Annotated[Principal, Depends(escritura)],
    repository: Annotated[AuditoriasRepository, Depends(get_repository)],
):
    if evento.actor_id != principal.actor_id or evento.modulo not in principal.modulos:
        # Juan Felipe: causa acotada para el runbook 401/403 (sin el token ni el actor).
        logger.warning("Evento rechazado: actor o módulo distinto de la identidad", extra={
            "modulo": evento.modulo, "status_code": 403,
            "causa": "actor_distinto" if evento.actor_id != principal.actor_id else "modulo_no_autorizado",
        })
        raise HTTPException(403, "El actor o módulo no corresponde a la identidad autorizada")
    try:
        registrado, nuevo = repository.crear(evento)
    except ConflictoEvento:
        logger.warning("Conflicto de evento de auditoría", extra={"modulo": evento.modulo, "status_code": 409})
        raise HTTPException(409, "El id_evento ya fue utilizado con otros datos") from None
    response.status_code = 201 if nuevo else 200
    # Juan Felipe: se cuenta DESPUÉS de que el repositorio confirmó la inserción;
    # nuevo=False (reintento idéntico) no es otro evento y va a su propio contador.
    if nuevo:
        observabilidad.evento_registrado(evento.modulo, evento.accion)
    else:
        observabilidad.evento_duplicado(evento.modulo)
    logger.info("Auditoría creada" if nuevo else "Auditoría ya registrada", extra={
        "auditoria_id": str(registrado.id), "modulo": evento.modulo,
        "accion": evento.accion, "nuevo": nuevo,
    })
    return registrado


@router.get("", response_model=PaginaAuditorias)
def listar_auditorias(
    principal: Annotated[Principal, Depends(lectura)],
    repository: Annotated[AuditoriasRepository, Depends(get_repository)],
    modulo: Modulo | None = None,
    actor_id: Texto | None = None,
    accion: Accion | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    if modulo is not None and accion is not None and accion not in ACCIONES_POR_MODULO[modulo]:
        raise HTTPException(422, "La acción no corresponde al módulo indicado")
    pagina = repository.listar(modulo=modulo, actor_id=actor_id, accion=accion, limit=limit, offset=offset)
    # Juan Felipe: log de consulta con filtros acotados; el valor de actor_id no se escribe.
    logger.info("Consulta de auditorías", extra={
        "modulo": modulo, "accion": accion, "filtro_actor": actor_id is not None,
        "limit": limit, "offset": offset, "total": pagina.total, "devueltos": len(pagina.items),
    })
    return pagina


@router.get("/{id}", response_model=AuditoriaEvento)
def obtener_auditoria(
    id: UUID,
    principal: Annotated[Principal, Depends(lectura)],
    repository: Annotated[AuditoriasRepository, Depends(get_repository)],
):
    try:
        evento = repository.obtener(str(id))
    except AuditoriaNoEncontrada:
        logger.warning("Auditoría no encontrada", extra={"auditoria_id": str(id), "method": "GET"})
        raise HTTPException(404, "Auditoría no encontrada") from None
    logger.info("Auditoría consultada", extra={"auditoria_id": str(id), "modulo": evento.modulo})
    return evento

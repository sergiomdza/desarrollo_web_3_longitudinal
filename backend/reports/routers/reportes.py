"""Endpoints CRUD de la entidad `reporte`, con logs de dominio."""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pymongo import ReturnDocument

import dependencias
from auth import Token, puede_eliminar, puede_escribir
from database import reportes
from estadisticas import en_periodo, metricas_de_reporte
from metrics import REPORTES_CREADOS
from schemas import ReporteCreate, ReporteGenerar, ReporteOut, ReporteUpdate, RespuestaError, TipoReporte
from utils import parse_id, to_out

router = APIRouter(prefix="/reportes", tags=["reportes"])
logger = logging.getLogger("reportes.router")


RESPUESTAS_AUTH = {
    401: {"description": "Falta el token o no es válido"},
    403: {"description": "El rol no tiene permiso"},
    502: {"model": RespuestaError, "description": "Una dependencia respondió algo inválido"},
    503: {"model": RespuestaError, "description": "Una dependencia no está disponible"},
    504: {"model": RespuestaError, "description": "Una dependencia tardó demasiado"},
}
NO_ENCONTRADO = {404: {"description": "El reporte no existe"}}


def _guardar(doc: dict, origen: str) -> dict:
    doc["creado_en"] = datetime.now(timezone.utc)
    doc["_id"] = reportes.insert_one(doc).inserted_id
    REPORTES_CREADOS.labels(doc["tipo"], origen).inc()
    logger.info(
        "Reporte creado",
        extra={
            "reporte_id": str(doc["_id"]),
            "tipo": doc["tipo"],
            "origen": origen,
            "status_code": 201,
        },
    )
    return to_out(doc)


@router.post(
    "",
    response_model=ReporteOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(puede_escribir)],
    responses=RESPUESTAS_AUTH,
)
def crear_reporte(reporte: ReporteCreate):
    return _guardar(reporte.model_dump(), "manual")


@router.post(
    "/generar",
    response_model=ReporteOut,
    status_code=status.HTTP_201_CREATED,
    responses=RESPUESTAS_AUTH,
)
def generar_reporte(pedido: ReporteGenerar, token: Token, usuario: dict = Depends(puede_escribir)):
    """Calcula las métricas con datos en vivo de Préstamos y Categorías y guarda el reporte.

    Aquí no hay degradación: un reporte guardado con la mitad de los datos sería engañoso,
    así que si falla una dependencia que el tipo necesita se responde el error y no se guarda.
    """
    prestamos, activos = [], []
    if pedido.tipo != "inventario":
        prestamos = en_periodo(
            dependencias.obtener_prestamos(token), pedido.periodo_inicio, pedido.periodo_fin
        )
    if pedido.tipo != "prestamos":
        activos = dependencias.obtener_activos(token)
    return _guardar(
        {
            **pedido.model_dump(),
            "generado_por": usuario["email"],
            "metricas": metricas_de_reporte(pedido.tipo, prestamos, activos),
        },
        "generado",
    )


@router.get("", response_model=list[ReporteOut])
def listar_reportes(
    tipo: TipoReporte | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    """Lista reportes del más reciente al más antiguo, opcionalmente de un solo tipo."""
    filtro = {"tipo": tipo} if tipo else {}
    return [to_out(d) for d in reportes.find(filtro).sort("creado_en", -1).skip(skip).limit(limit)]


@router.get("/{reporte_id}", response_model=ReporteOut, responses=NO_ENCONTRADO)
def obtener_reporte(reporte_id: str):
    doc = reportes.find_one({"_id": parse_id(reporte_id)})
    if doc is None:
        logger.warning("Reporte no encontrado", extra={"reporte_id": reporte_id, "status_code": 404})
        raise HTTPException(status_code=404, detail="Reporte no encontrado")
    return to_out(doc)


@router.put(
    "/{reporte_id}",
    response_model=ReporteOut,
    dependencies=[Depends(puede_escribir)],
    responses={**RESPUESTAS_AUTH, **NO_ENCONTRADO},
)
def actualizar_reporte(reporte_id: str, cambios: ReporteUpdate):
    oid = parse_id(reporte_id)
    data = cambios.model_dump(exclude_unset=True)
    if not data:
        doc = reportes.find_one({"_id": oid})
    else:
        doc = reportes.find_one_and_update({"_id": oid}, {"$set": data}, return_document=ReturnDocument.AFTER)
    if doc is None:
        logger.warning(
            "Reporte no encontrado al actualizar",
            extra={"reporte_id": reporte_id, "status_code": 404},
        )
        raise HTTPException(status_code=404, detail="Reporte no encontrado")
    logger.info(
        "Reporte actualizado",
        extra={"reporte_id": reporte_id, "campos_actualizados": sorted(data), "status_code": 200},
    )
    return to_out(doc)


@router.delete(
    "/{reporte_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(puede_eliminar)],
    responses={**RESPUESTAS_AUTH, **NO_ENCONTRADO},
)
def eliminar_reporte(reporte_id: str):
    result = reportes.delete_one({"_id": parse_id(reporte_id)})
    if result.deleted_count == 0:
        logger.warning(
            "Reporte no encontrado al eliminar",
            extra={"reporte_id": reporte_id, "status_code": 404},
        )
        raise HTTPException(status_code=404, detail="Reporte no encontrado")
    logger.info("Reporte eliminado", extra={"reporte_id": reporte_id, "status_code": 204})
    return Response(status_code=status.HTTP_204_NO_CONTENT)

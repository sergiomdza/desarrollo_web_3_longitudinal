"""Estadísticas en vivo, calculadas con los datos de Préstamos y Categorías."""

import logging

from fastapi import APIRouter

import dependencias
import estadisticas
from auth import Token
from dependencias import DependenciaError
from metrics import ESTADISTICAS_TOTAL
from schemas import EstadisticasActivos, EstadisticasPrestamos, RespuestaError, Resumen

router = APIRouter(
    prefix="/estadisticas",
    tags=["estadisticas"],
    responses={
        401: {"description": "Falta el token o no es válido"},
        403: {"description": "El usuario no tiene permiso"},
        502: {"model": RespuestaError, "description": "La dependencia respondió algo inválido"},
        503: {"model": RespuestaError, "description": "La dependencia no está disponible"},
        504: {"model": RespuestaError, "description": "La dependencia tardó demasiado"},
    },
)
logger = logging.getLogger("reportes.estadisticas")


@router.get("/prestamos", response_model=EstadisticasPrestamos)
def estadisticas_prestamos(token: Token):
    """Totales por estado y aprobación, vencidos, duración promedio y activos más pedidos."""
    datos = estadisticas.de_prestamos(dependencias.obtener_prestamos(token))
    ESTADISTICAS_TOTAL.labels("prestamos", "completa").inc()
    return datos


@router.get("/activos", response_model=EstadisticasActivos)
def estadisticas_activos(token: Token):
    """Totales por estado, categoría y ubicación, valor del catálogo y tasa de ocupación."""
    datos = estadisticas.de_activos(dependencias.obtener_activos(token))
    ESTADISTICAS_TOTAL.labels("activos", "completa").inc()
    return datos


@router.get("/resumen", response_model=Resumen)
def resumen(token: Token):
    """Ambas estadísticas. Si una dependencia falla responde con la otra y
    `degradado: true`; solo devuelve error si fallan las dos."""
    partes = {"prestamos": None, "activos": None}
    fallas: list[DependenciaError] = []
    for nombre, obtener, calcular in (
        ("prestamos", dependencias.obtener_prestamos, estadisticas.de_prestamos),
        ("activos", dependencias.obtener_activos, estadisticas.de_activos),
    ):
        try:
            partes[nombre] = calcular(obtener(token))
        except DependenciaError as exc:
            fallas.append(exc)

    if len(fallas) == len(partes):
        raise fallas[0]
    if fallas:
        logger.warning(
            "Resumen degradado: se respondió sin una dependencia",
            extra={"destino": fallas[0].dependencia, "motivo": fallas[0].motivo, "status_code": 200},
        )
    ESTADISTICAS_TOTAL.labels("resumen", "degradada" if fallas else "completa").inc()
    return {
        **partes,
        "degradado": bool(fallas),
        "dependencias_no_disponibles": [f.dependencia for f in fallas],
    }

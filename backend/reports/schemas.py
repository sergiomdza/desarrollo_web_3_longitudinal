"""Modelos Pydantic para validar entradas y salidas de la API."""

from datetime import datetime, timezone
from typing import Literal, Optional, get_args

from pydantic import BaseModel, Field, model_validator

TipoReporte = Literal["uso_activos", "prestamos", "inventario", "mantenimiento"]
TIPOS_REPORTE: tuple[str, ...] = get_args(TipoReporte)
# "mantenimiento" no se puede generar: ningún módulo expone esos datos.
TipoGenerable = Literal["uso_activos", "prestamos", "inventario"]


def _validar_periodo(inicio: datetime, fin: datetime) -> None:
    inicio, fin = (f if f.tzinfo else f.replace(tzinfo=timezone.utc) for f in (inicio, fin))
    if fin < inicio:
        raise ValueError("periodo_fin no puede ser anterior a periodo_inicio")


class ReporteBase(BaseModel):
    titulo: str = Field(..., min_length=3, max_length=120)
    tipo: TipoReporte
    descripcion: Optional[str] = Field(None, max_length=500)
    periodo_inicio: datetime
    periodo_fin: datetime
    generado_por: str = Field(..., min_length=2)
    metricas: dict[str, float] = Field(default_factory=dict)


class ReporteCreate(ReporteBase):
    @model_validator(mode="after")
    def periodo_valido(self):
        _validar_periodo(self.periodo_inicio, self.periodo_fin)
        return self


class ReporteGenerar(BaseModel):
    """Pide un reporte cuyas métricas calcula el servicio con datos de otros módulos."""

    titulo: str = Field(..., min_length=3, max_length=120)
    tipo: TipoGenerable
    descripcion: Optional[str] = Field(None, max_length=500)
    periodo_inicio: datetime
    periodo_fin: datetime

    @model_validator(mode="after")
    def periodo_valido(self):
        _validar_periodo(self.periodo_inicio, self.periodo_fin)
        return self


class ReporteUpdate(BaseModel):
    titulo: Optional[str] = Field(None, min_length=3, max_length=120)
    tipo: Optional[TipoReporte] = None
    descripcion: Optional[str] = Field(None, max_length=500)
    periodo_inicio: Optional[datetime] = None
    periodo_fin: Optional[datetime] = None
    generado_por: Optional[str] = Field(None, min_length=2)
    metricas: Optional[dict[str, float]] = None


class ReporteOut(ReporteBase):
    id: str
    creado_en: datetime


class ActivoSolicitado(BaseModel):
    id_activo: str
    solicitudes: int


class EstadisticasPrestamos(BaseModel):
    total: int
    por_estado: dict[str, int]
    por_aprobacion: dict[str, int]
    vencidos: int
    duracion_promedio_dias: float
    activos_mas_solicitados: list[ActivoSolicitado]


class EstadisticasActivos(BaseModel):
    total: int
    por_estado: dict[str, int]
    por_categoria: dict[str, int]
    por_ubicacion: dict[str, int]
    valor_total: float
    tasa_ocupacion: float


class Resumen(BaseModel):
    prestamos: Optional[EstadisticasPrestamos]
    activos: Optional[EstadisticasActivos]
    degradado: bool
    dependencias_no_disponibles: list[str]


class RespuestaError(BaseModel):
    """Cuerpo de los 502, 503 y 504 causados por una dependencia."""

    detail: str
    dependencia: str
    motivo: str
    request_id: Optional[str]

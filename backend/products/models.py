from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Categoria(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=80)
    descripcion: Optional[str] = Field(default=None, max_length=250)


class Ubicacion(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=80)
    sede: str = Field(..., min_length=1, max_length=80)
    piso: Optional[int] = Field(default=None, ge=0)


class EstadoActivo(str, Enum):
    """Disponibilidad del producto: lo cambia Préstamos al prestarlo o devolverlo."""

    LIBRE = "libre"
    PRESTADO = "prestado"


# Estados del Parcial 2 -> estado actual. database.migrar_estados() los convierte
# al arrancar para que los productos ya guardados sigan siendo válidos.
ESTADOS_ANTERIORES: dict[str, EstadoActivo] = {
    "disponible": EstadoActivo.LIBRE,
    "en_uso": EstadoActivo.PRESTADO,
    "mantenimiento": EstadoActivo.LIBRE,
    "baja": EstadoActivo.LIBRE,
}


class ActivoBase(BaseModel):
    codigo: str = Field(..., min_length=1, max_length=50)
    nombre: str = Field(..., min_length=1, max_length=120)
    categoria: Categoria
    ubicacion: Ubicacion
    estado: EstadoActivo = EstadoActivo.LIBRE
    valor_adquisicion: float = Field(..., gt=0)
    descripcion: Optional[str] = Field(default=None, max_length=500)


class ActivoCreate(ActivoBase):
    pass


class ActivoUpdate(ActivoBase):
    pass


class Activo(ActivoBase):
    id: str


class CambioEstado(BaseModel):
    """Body de PATCH /activos/{id}/estado (lo usa Préstamos)."""

    estado: EstadoActivo

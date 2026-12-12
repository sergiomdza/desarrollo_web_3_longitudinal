"""Contrato de datos de la bitácora y modelos del CRUD histórico."""

from datetime import datetime, timezone
from enum import StrEnum
from math import isfinite
from typing import Annotated, Literal
from uuid import UUID

from bson import BSON
from bson.errors import InvalidDocument
from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, JsonValue,
    StringConstraints, field_validator, model_validator,
)

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Modulo(StrEnum):
    USUARIOS = "usuarios"
    PRODUCTOS = "productos"
    PRESTAMOS = "prestamos"


class Accion(StrEnum):
    CREAR = "crear"
    MODIFICAR = "modificar"
    ELIMINAR = "eliminar"
    CAMBIAR_ROL = "cambiar_rol"
    SOLICITAR = "solicitar"
    APROBAR = "aprobar"
    DEVOLVER = "devolver"


ACCIONES_POR_MODULO = {
    Modulo.USUARIOS: {Accion.CREAR, Accion.ELIMINAR, Accion.CAMBIAR_ROL},
    Modulo.PRODUCTOS: {Accion.CREAR, Accion.MODIFICAR, Accion.ELIMINAR},
    Modulo.PRESTAMOS: {Accion.SOLICITAR, Accion.APROBAR, Accion.DEVOLVER},
}


def utc_milisegundos(valor: datetime) -> datetime:
    valor = valor.astimezone(timezone.utc)
    return valor.replace(microsecond=(valor.microsecond // 1000) * 1000)


class AuditoriaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id_evento: UUID
    modulo: Modulo
    accion: Accion
    actor_id: Texto
    recurso_id: Texto
    fecha: AwareDatetime
    detalles: dict[str, JsonValue] = Field(min_length=1)

    @field_validator("fecha")
    @classmethod
    def normalizar_fecha(cls, valor: datetime) -> datetime:
        return utc_milisegundos(valor)

    @field_validator("detalles")
    @classmethod
    def validar_detalles(cls, valor: dict[str, JsonValue]) -> dict[str, JsonValue]:
        def revisar(dato, nivel=0):
            if nivel > 20:
                raise ValueError("Los detalles superan los 20 niveles permitidos")
            if isinstance(dato, dict):
                for clave, contenido in dato.items():
                    if not clave or clave.startswith("$") or "." in clave or "\x00" in clave:
                        raise ValueError("Clave de detalles no válida para MongoDB")
                    revisar(contenido, nivel + 1)
            elif isinstance(dato, float) and not isfinite(dato):
                raise ValueError("Los detalles requieren números finitos")
            elif isinstance(dato, list):
                for contenido in dato:
                    revisar(contenido, nivel + 1)
        revisar(valor)
        try:
            contenido = BSON.encode({"detalles": valor})
        except (OverflowError, InvalidDocument, ValueError) as exc:
            raise ValueError("Los detalles contienen un valor no compatible con BSON") from exc
        if len(contenido) > 65536:
            raise ValueError("Los detalles superan el límite de 64 KiB BSON")
        return valor

    @model_validator(mode="after")
    def validar_accion(self):
        if self.accion not in ACCIONES_POR_MODULO[self.modulo]:
            raise ValueError("La acción no corresponde al módulo indicado")
        return self


class AuditoriaEvento(AuditoriaCreate):
    id: UUID
    registrada_en: AwareDatetime
    version_esquema: Literal[2] = 2


class PaginaAuditorias(BaseModel):
    items: list[AuditoriaEvento]
    total: int
    limit: int
    offset: int


# Los datos del Proyecto 1 no se convierten en eventos: les falta módulo/recurso.
class Auditoria(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(gt=0, le=2147483647, strict=True)
    nombre: str = Field(min_length=1)
    usuario: str = Field(min_length=1)
    fecha: datetime


class AuditoriaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nombre: str | None = Field(default=None, min_length=1)
    usuario: str | None = Field(default=None, min_length=1)
    fecha: datetime | None = None

    @model_validator(mode="after")
    def no_nulos_explicitos(self):
        if any(getattr(self, campo) is None for campo in self.model_fields_set):
            raise ValueError("Los campos históricos no pueden ser nulos")
        return self

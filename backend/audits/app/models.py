from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, JsonValue,
    StringConstraints, field_validator, model_validator,
)

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class AuditoriaCreate(BaseModel):
    """Evento enviado por Productos o Préstamos después de confirmar su operación."""

    model_config = ConfigDict(extra="forbid")

    id_evento: UUID
    modulo: Literal["productos", "prestamos"]
    accion: Literal["crear", "modificar", "eliminar", "solicitar", "aprobar", "devolver"]
    recurso_id: Texto
    fecha: AwareDatetime
    detalles: dict[str, JsonValue] = Field(min_length=1)

    @model_validator(mode="after")
    def validar_accion_modulo(self):
        permitidas = {
            "productos": {"crear", "modificar", "eliminar"},
            "prestamos": {"solicitar", "aprobar", "devolver"},
        }
        if self.accion not in permitidas[self.modulo]:
            raise ValueError("La acción no corresponde al módulo indicado")
        return self

    @field_validator("fecha")
    @classmethod
    def normalizar_fecha(cls, valor: datetime) -> datetime:
        # MongoDB guarda fechas con precisión de milisegundos.
        valor = valor.astimezone(timezone.utc)
        return valor.replace(microsecond=(valor.microsecond // 1000) * 1000)

    @field_validator("detalles")
    @classmethod
    def validar_claves_mongodb(cls, valor: dict[str, Any]) -> dict[str, Any]:
        def revisar(dato):
            if isinstance(dato, dict):
                for clave, contenido in dato.items():
                    if not clave or clave.startswith("$") or "." in clave or "\x00" in clave:
                        raise ValueError("Los detalles contienen una clave no válida para MongoDB")
                    revisar(contenido)
            elif isinstance(dato, list):
                for contenido in dato:
                    revisar(contenido)
        revisar(valor)
        return valor


class AuditoriaCreada(AuditoriaCreate):
    id: str
    usuario: Texto
    registrada_en: AwareDatetime


class AuditoriasPorUsuario(BaseModel):
    usuario: str
    total: int
    limit: int
    skip: int
    auditorias: list[AuditoriaCreada]

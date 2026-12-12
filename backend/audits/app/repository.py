"""Persistencia de eventos. La unicidad se resuelve en MongoDB, entre réplicas."""

from datetime import datetime, timezone
from uuid import uuid4

from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError

from app.models import AuditoriaCreate, AuditoriaEvento, PaginaAuditorias, utc_milisegundos


class ConflictoEvento(Exception):
    pass


class AuditoriaNoEncontrada(Exception):
    pass


def _evento(documento: dict) -> AuditoriaEvento:
    return AuditoriaEvento.model_validate({k: v for k, v in documento.items() if k != "_id"})


class AuditoriasRepository:
    def __init__(self, collection):
        self.collection = collection

    def crear(self, evento: AuditoriaCreate) -> tuple[AuditoriaEvento, bool]:
        datos = evento.model_dump(mode="python")
        datos["id_evento"] = str(evento.id_evento)
        datos["modulo"] = evento.modulo.value
        datos["accion"] = evento.accion.value
        documento = {
            **datos,
            # Protección nativa incluso antes de preparar los índices secundarios.
            "_id": f"evento:{evento.modulo}:{evento.id_evento}",
            "id": str(uuid4()),
            "registrada_en": utc_milisegundos(datetime.now(timezone.utc)),
            "version_esquema": 2,
        }
        try:
            self.collection.insert_one(documento)
        except DuplicateKeyError:
            existente = self.collection.find_one({
                "version_esquema": 2,
                "modulo": datos["modulo"],
                "id_evento": datos["id_evento"],
            })
            if existente is None:
                # Otro índice único falló: no atribuirlo a un reintento exitoso.
                raise
            if any(existente.get(campo) != valor for campo, valor in datos.items()):
                raise ConflictoEvento from None
            return _evento(existente), False
        return _evento(documento), True

    def obtener(self, identificador: str) -> AuditoriaEvento:
        documento = self.collection.find_one({"version_esquema": 2, "id": identificador})
        if documento is None:
            raise AuditoriaNoEncontrada
        return _evento(documento)

    def listar(self, *, modulo=None, actor_id=None, accion=None, limit=50, offset=0) -> PaginaAuditorias:
        filtro = {"version_esquema": 2}
        for campo, valor in (("modulo", modulo), ("actor_id", actor_id), ("accion", accion)):
            if valor is not None:
                filtro[campo] = str(valor)
        cursor = self.collection.find(filtro).sort([
            ("fecha", DESCENDING), ("id", DESCENDING),
        ]).skip(offset).limit(limit)
        return PaginaAuditorias(
            items=[_evento(doc) for doc in cursor],
            total=self.collection.count_documents(filtro), limit=limit, offset=offset,
        )

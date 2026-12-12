from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
from pymongo.errors import DuplicateKeyError

from app.models import AuditoriaCreate
from app.repository import AuditoriasRepository, ConflictoEvento


def test_duplicate_key_de_otro_indice_no_se_disfraza(evento):
    collection = Mock()
    collection.insert_one.side_effect = DuplicateKeyError("otro índice")
    collection.find_one.return_value = None
    with pytest.raises(DuplicateKeyError):
        AuditoriasRepository(collection).crear(AuditoriaCreate(**evento))


def test_conflicto_compara_todos_los_campos(evento):
    collection = Mock()
    collection.insert_one.side_effect = DuplicateKeyError("duplicado")
    collection.find_one.return_value = {**evento, "fecha": datetime.now(timezone.utc)}
    with pytest.raises(ConflictoEvento):
        AuditoriasRepository(collection).crear(AuditoriaCreate(**evento))


def test_filtro_orden_limite_se_ejecutan_en_mongo():
    collection = Mock()
    cursor = collection.find.return_value.sort.return_value.skip.return_value.limit.return_value
    cursor.__iter__ = Mock(return_value=iter([]))
    collection.count_documents.return_value = 0
    result = AuditoriasRepository(collection).listar(modulo="usuarios", actor_id="a", accion="crear", limit=5, offset=10)
    filtro = {"version_esquema": 2, "modulo": "usuarios", "actor_id": "a", "accion": "crear"}
    collection.find.assert_called_once_with(filtro)
    collection.find.return_value.sort.assert_called_once_with([("fecha", -1), ("id", -1)])
    collection.count_documents.assert_called_once_with(filtro)
    assert result.total == 0

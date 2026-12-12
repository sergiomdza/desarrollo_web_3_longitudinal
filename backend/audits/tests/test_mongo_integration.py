from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pymongo.errors import DuplicateKeyError, WriteError

from app.dependencies import Principal, get_principal
from app.main import app
from app.models import ACCIONES_POR_MODULO, AuditoriaCreate, Modulo
from app.repository import AuditoriasRepository
from app.schema import preparar_coleccion

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("modulo,accion", [(str(m), str(a)) for m, acciones in ACCIONES_POR_MODULO.items() for a in acciones])
def test_crea_nueve_acciones_y_consulta(client, collection, evento, modulo, accion):
    evento.update(modulo=modulo, accion=accion)
    response = client.post("/auditorias", json=evento)
    assert response.status_code == 201, response.text
    creado = response.json()
    assert creado["fecha"] == "2026-12-11T16:00:00.123000Z"
    assert "_id" not in creado
    assert client.get("/auditorias/" + creado["id"]).json() == creado
    assert collection.find_one({"id": creado["id"]})["fecha"].utcoffset().total_seconds() == 0


def test_reintento_identico_y_conflictos(client, collection, evento):
    primero = client.post("/auditorias", json=evento)
    repetido = client.post("/auditorias", json=evento)
    assert primero.status_code == 201
    assert repetido.status_code == 200
    assert primero.json() == repetido.json()
    for campo, valor in [("actor_id", "otro"), ("recurso_id", "otro"), ("detalles", {"cambio": True}), ("accion", "modificar"), ("fecha", "2026-12-11T17:00:00Z")]:
        # La identidad válida del nuevo actor no permite reutilizar el evento.
        if campo == "actor_id":
            app.dependency_overrides[get_principal] = lambda: Principal("otro", frozenset({"AUDITORIAS:POST", "AUDITORIAS:GET"}), frozenset(Modulo))
        response = client.post("/auditorias", json={**evento, campo: valor})
        assert response.status_code == 409, response.text
        if campo == "actor_id":
            app.dependency_overrides[get_principal] = lambda: Principal("actor-1", frozenset({"AUDITORIAS:POST", "AUDITORIAS:GET"}), frozenset(Modulo))
    assert collection.count_documents({"version_esquema": 2}) == 1


def test_concurrencia_real_entre_repositorios(collection, evento):
    dato = AuditoriaCreate(**evento)
    def insertar(_):
        # Cada petición construye su repositorio; comparten solo MongoDB.
        return AuditoriasRepository(collection).crear(dato)
    with ThreadPoolExecutor(max_workers=12) as pool:
        respuestas = list(pool.map(insertar, range(30)))
    assert sum(nuevo for _, nuevo in respuestas) == 1
    assert len({str(event.id) for event, _ in respuestas}) == 1
    assert collection.count_documents({}) == 1


def test_concurrencia_http(client, collection, evento):
    with ThreadPoolExecutor(max_workers=8) as pool:
        respuestas = list(pool.map(lambda _: client.post("/auditorias", json=evento), range(16)))
    assert sorted(r.status_code for r in respuestas) == [200] * 15 + [201]
    assert len({r.json()["id"] for r in respuestas}) == 1


def test_mismo_id_evento_distinto_modulo(client, collection, evento):
    assert client.post("/auditorias", json=evento).status_code == 201
    evento.update(modulo="usuarios", accion="crear")
    assert client.post("/auditorias", json=evento).status_code == 201
    assert collection.count_documents({}) == 2


def test_filtros_paginacion_y_empate_estable(client, collection, evento):
    for modulo, accion, actor in [("productos", "crear", "actor-1"), ("productos", "crear", "actor-1"), ("productos", "eliminar", "actor-1"), ("usuarios", "crear", "actor-1")]:
        body = {**evento, "id_evento": str(uuid4()), "modulo": modulo, "accion": accion, "actor_id": actor}
        assert client.post("/auditorias", json=body).status_code == 201
    for query, total in [("", 4), ("modulo=productos", 3), ("actor_id=actor-1", 4), ("accion=crear", 3), ("modulo=productos&actor_id=actor-1&accion=crear", 2), ("actor_id=nadie", 0)]:
        pagina = client.get("/auditorias?" + query).json()
        assert pagina["total"] == total
        assert len(pagina["items"]) == total
    primera = client.get("/auditorias?limit=2").json()
    segunda = client.get("/auditorias?limit=2&offset=2").json()
    ids = [a["id"] for a in primera["items"] + segunda["items"]]
    assert ids == sorted(ids, reverse=True)
    assert len(set(ids)) == 4
    assert client.get("/auditorias?offset=30").json()["items"] == []


def test_migracion_preserva_historicos_y_es_repetible(mongo_database):
    nombre = "historicos_" + uuid4().hex
    collection = mongo_database[nombre]
    original = {"id": 7, "nombre": "Acción histórica", "usuario": "actor-1", "fecha": datetime(2026, 9, 1, tzinfo=timezone.utc)}
    collection.insert_one(original)
    antes = collection.find_one({"id": 7})
    preparar_coleccion(mongo_database, nombre)
    preparar_coleccion(mongo_database, nombre)
    assert collection.find_one({"id": 7}) == antes
    assert collection.count_documents({}) == 1
    nuevo, _ = AuditoriasRepository(collection).crear(AuditoriaCreate(id_evento=uuid4(), modulo="usuarios", accion="crear", actor_id="actor-1", recurso_id="u-1", fecha=datetime.now(timezone.utc), detalles={"alta": True}))
    assert AuditoriasRepository(collection).listar().total == 1
    assert collection.count_documents({}) == 2
    assert "idx_evento_unico" in collection.index_information()
    mongo_database.drop_collection(nombre)


def test_esquema_y_unicidad_rechazan_escrituras_invalidas(collection, evento):
    creado, _ = AuditoriasRepository(collection).crear(AuditoriaCreate(**evento))
    guardado = collection.find_one({"id": str(creado.id)})
    copia = deepcopy(guardado)
    copia.pop("_id")
    copia["id"] = str(uuid4())
    with pytest.raises(DuplicateKeyError):
        collection.insert_one(copia)
    copia["id_evento"] = str(uuid4())
    copia["accion"] = "aprobar"
    with pytest.raises(WriteError, match="validation"):
        collection.insert_one(copia)
    copia["accion"] = "crear"
    copia.pop("actor_id")
    with pytest.raises(WriteError):
        collection.insert_one(copia)


def test_crud_historico_aislado(client, collection, evento):
    original = {"id": 1, "nombre": "Histórica", "usuario": "actor-1", "fecha": "2026-09-01T00:00:00Z"}
    assert client.post("/legacy/auditorias", json=original).status_code == 201
    assert client.post("/legacy/auditorias", json=original).status_code == 409
    assert client.get("/legacy/auditorias/1").status_code == 200
    assert len(client.get("/legacy/auditorias").json()) == 1
    assert client.get("/auditorias").json()["total"] == 0
    evento_v2 = client.post("/auditorias", json=evento).json()
    assert client.put("/legacy/auditorias/1", json={"nombre": "Actualizada"}).json()["nombre"] == "Actualizada"
    assert client.put("/legacy/auditorias/1", json={}).status_code == 200
    assert client.put("/legacy/auditorias/1", json={"nombre": None}).status_code == 422
    assert client.delete("/legacy/auditorias/1").status_code == 200
    assert client.delete("/legacy/auditorias/1").status_code == 404
    assert client.get("/legacy/auditorias/1").status_code == 404
    assert client.get("/auditorias/" + evento_v2["id"]).status_code == 200
    assert client.put("/auditorias/" + evento_v2["id"], json={}).status_code == 405
    assert client.delete("/auditorias/" + evento_v2["id"]).status_code == 405


def test_historicos_con_permisos_y_actor(client, collection, principal):
    from dataclasses import replace
    payload = {"id": 1, "nombre": "n", "usuario": "otro", "fecha": "2026-09-01T00:00:00Z"}
    assert client.post("/legacy/auditorias", json=payload).status_code == 403
    app.dependency_overrides[get_principal] = lambda: replace(principal, permisos=frozenset({"AUDITORIAS:GET"}))
    assert client.put("/legacy/auditorias/1", json={}).status_code == 403
    assert client.delete("/legacy/auditorias/1").status_code == 403


def test_indices_ordenan_sin_sort_bloqueante(collection, evento):
    for _ in range(3):
        dato = {**evento, "id_evento": str(uuid4())}
        AuditoriasRepository(collection).crear(AuditoriaCreate(**dato))
    explicacion = collection.find({"version_esquema": 2, "modulo": "productos", "actor_id": "actor-1", "accion": "crear"}).sort([("fecha", -1), ("id", -1)]).hint("idx_eventos_filtros_fecha_id").explain()
    def etapas(nodo):
        if isinstance(nodo, dict):
            if "stage" in nodo:
                yield nodo["stage"]
            for valor in nodo.values():
                yield from etapas(valor)
        elif isinstance(nodo, list):
            for valor in nodo:
                yield from etapas(valor)
    assert "SORT" not in list(etapas(explicacion["queryPlanner"]["winningPlan"]))


def test_cli_prepara_esquema_sin_semillas(mongo_database):
    import json
    import os
    import subprocess
    import sys
    nombre = "cli_" + uuid4().hex
    entorno = {**os.environ, "MONGO_URI": os.environ["MONGO_TEST_URI"], "MONGO_DB": mongo_database.name, "MONGO_COLLECTION": nombre, "MONGO_TIMEOUT_MS": "2000"}
    for _ in range(2):
        proceso = subprocess.run([sys.executable, "-m", "app.schema"], env=entorno, capture_output=True, text=True, timeout=10)
        assert proceso.returncode == 0, proceso.stdout + proceso.stderr
        registro = json.loads(proceso.stdout.strip().splitlines()[-1])
        assert registro["message"] == "Esquema de auditorías preparado sin modificar documentos"
    assert mongo_database[nombre].count_documents({}) == 0
    assert "idx_evento_unico" in mongo_database[nombre].index_information()
    mongo_database.drop_collection(nombre)


def test_deduplicacion_nativa_antes_de_indices_secundarios(mongo_database, evento):
    nombre = "sin_indices_" + uuid4().hex
    collection = mongo_database[nombre]
    dato = AuditoriaCreate(**evento)
    with ThreadPoolExecutor(max_workers=8) as pool:
        resultados = list(pool.map(lambda _: AuditoriasRepository(collection).crear(dato), range(16)))
    assert sum(nuevo for _, nuevo in resultados) == 1
    assert collection.count_documents({}) == 1
    mongo_database.drop_collection(nombre)

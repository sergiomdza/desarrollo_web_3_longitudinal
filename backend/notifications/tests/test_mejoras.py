"""Mejoras encontradas con la prueba de carga: caché de contactos e índices."""

from app import db
from tests.conftest import payload


async def test_cache_de_contactos_evita_llamar_otra_vez_a_usuarios(
    client, users_api, monkeypatch
):
    monkeypatch.setenv("USERS_CACHE_SECONDS", "60")

    await client.post("/notificaciones", json=payload(codigo="CACHE-1"))
    await client.post("/notificaciones", json=payload(codigo="CACHE-2"))

    assert users_api["usuario"].call_count == 1
    texto = (await client.get("/metrics")).text
    assert 'dependencia_cache_total{destino="usuarios",resultado="hit"}' in texto


async def test_las_fallas_no_se_guardan_en_cache(client, users_api, monkeypatch):
    monkeypatch.setenv("USERS_CACHE_SECONDS", "60")
    users_api.get("/usuarios/nadie").respond(404)

    for _ in range(2):
        response = await client.post(
            "/notificaciones", json=payload(codigo="X-NADIE", destinatario_id="nadie")
        )
        assert response.status_code == 422
    assert users_api.calls.call_count == 2


async def test_indices_del_listado(database):
    await db.crear_indices_listado(database)
    indices = await database[db.COLLECTION_NAME].index_information()
    claves = {tuple(i["key"]) for i in indices.values()}
    assert (("estado", 1), ("created_at", -1)) in claves
    assert (("destinatario_id", 1), ("created_at", -1)) in claves

"""Pruebas de la API: CRUD, errores 4xx e integración con Usuarios."""

import json
import logging

import httpx

from tests.conftest import USUARIO, payload

INEXISTENTE = "000000000000000000000000"


# --- CRUD ------------------------------------------------------------------


async def test_crear_notificacion_guarda_contacto_de_usuarios(client, users_api):
    response = await client.post("/notificaciones", json=payload())

    assert response.status_code == 201
    body = response.json()
    assert body["contacto"] == {"nombre": "Ana López", "email": USUARIO["email"]}
    assert body["contacto_pendiente"] is False
    assert users_api["usuario"].called


async def test_crud_completo(client):
    creada = (await client.post("/notificaciones", json=payload())).json()
    nid = creada["id"]

    listado = await client.get("/notificaciones", params={"estado": "pendiente"})
    assert listado.status_code == 200
    assert listado.json()["total"] == 1

    obtenida = await client.get(f"/notificaciones/{nid}")
    assert obtenida.status_code == 200
    assert obtenida.json()["codigo"] == "TEST-001"

    actualizada = await client.put(
        f"/notificaciones/{nid}", json={"titulo": "Editada", "estado": "enviada"}
    )
    assert actualizada.status_code == 200
    assert actualizada.json()["estado"] == "enviada"

    leida = await client.patch(f"/notificaciones/{nid}/leida")
    assert leida.status_code == 200
    assert leida.json()["leida_at"] is not None

    assert (await client.delete(f"/notificaciones/{nid}")).status_code == 204
    assert (await client.get(f"/notificaciones/{nid}")).status_code == 404


async def test_codigo_duplicado_devuelve_409(client):
    await client.post("/notificaciones", json=payload())
    response = await client.post("/notificaciones", json=payload())
    assert response.status_code == 409


async def test_despachar_marca_como_enviadas_las_vencidas(client):
    await client.post(
        "/notificaciones",
        json=payload(codigo="PROG-1", fecha_programada="2020-01-01T00:00:00Z"),
    )
    response = await client.post("/notificaciones/despachar")
    assert response.status_code == 200
    assert response.json() == {"despachadas": 1}


# --- Errores 4xx -------------------------------------------------------------


async def test_id_inexistente_devuelve_404(client):
    for method in ("GET", "DELETE", "PATCH"):
        path = f"/notificaciones/{INEXISTENTE}" + ("/leida" if method == "PATCH" else "")
        response = await client.request(method, path)
        assert response.status_code == 404, method

    response = await client.put(f"/notificaciones/{INEXISTENTE}", json={"titulo": "Nuevo"})
    assert response.status_code == 404


async def test_payload_invalido_devuelve_422(client, users_api):
    response = await client.post("/notificaciones", json={"codigo": "x", "tipo": "no_existe"})

    assert response.status_code == 422
    campos = {e["loc"][-1] for e in response.json()["detail"]}
    assert {"codigo", "tipo", "canal", "titulo"} <= campos
    # La validación ocurre antes de llamar a Usuarios.
    assert not users_api["usuario"].called


async def test_id_mal_formado_y_update_vacio_devuelven_400(client):
    assert (await client.get("/notificaciones/abc")).status_code == 400
    creada = (await client.post("/notificaciones", json=payload())).json()
    assert (await client.put(f"/notificaciones/{creada['id']}", json={})).status_code == 400


async def test_destinatario_inexistente_en_usuarios_devuelve_422(client, users_api):
    users_api.get("/usuarios/no-existe").respond(404, json={"detail": "no encontrado"})

    response = await client.post("/notificaciones", json=payload(destinatario_id="no-existe"))

    assert response.status_code == 422
    assert "no existe en Usuarios" in response.json()["detail"]


# --- Falla de la dependencia (Usuarios) ------------------------------------


async def test_usuarios_caido_devuelve_503_controlado_y_log_error(client, users_api, caplog):
    ruta = users_api.get(f"/usuarios/{USUARIO['id']}").mock(
        side_effect=httpx.ConnectError("Connection refused")
    )

    with caplog.at_level(logging.WARNING):
        response = await client.post(
            "/notificaciones", json=payload(), headers={"X-Request-Id": "req-caido-1"}
        )

    assert response.status_code == 503
    body = response.json()
    assert body["dependencia"] == "usuarios"
    assert body["request_id"] == "req-caido-1"
    assert "Connection refused" in body["causa"]
    # 1 intento + 2 reintentos con espera creciente.
    assert ruta.call_count == 3

    error = next(r for r in caplog.records if r.getMessage() == "Fallo la llamada a dependencia")
    assert error.levelname == "ERROR"
    assert error.destino == "usuarios"
    assert "Connection refused" in error.causa


async def test_usuarios_lento_devuelve_504_sin_reintentar(client, users_api):
    ruta = users_api.get(f"/usuarios/{USUARIO['id']}").mock(
        side_effect=httpx.ReadTimeout("timed out")
    )

    response = await client.post("/notificaciones", json=payload())

    assert response.status_code == 504
    assert response.json()["dependencia"] == "usuarios"
    assert ruta.call_count == 1


async def test_usuarios_responde_500_devuelve_502(client, users_api):
    users_api.get(f"/usuarios/{USUARIO['id']}").respond(500)
    response = await client.post("/notificaciones", json=payload())
    assert response.status_code == 502


async def test_usuarios_respuesta_invalida_devuelve_502(client, users_api):
    users_api.get(f"/usuarios/{USUARIO['id']}").respond(200, json={"inesperado": True})
    response = await client.post("/notificaciones", json=payload())
    assert response.status_code == 502
    assert "inválida" in response.json()["causa"]


async def test_usuarios_se_recupera_en_el_reintento(client, users_api):
    users_api.get(f"/usuarios/{USUARIO['id']}").mock(
        side_effect=[httpx.ConnectError("refused"), httpx.Response(200, json=USUARIO)]
    )
    response = await client.post("/notificaciones", json=payload())
    assert response.status_code == 201


async def test_cambiar_destinatario_vuelve_a_consultar_usuarios(client, users_api):
    otro = {**USUARIO, "id": "otro", "nombre": "Luis", "email": "luis@unimodelo.edu.mx"}
    users_api.get("/usuarios/otro").respond(200, json=otro)
    creada = (await client.post("/notificaciones", json=payload())).json()

    response = await client.put(f"/notificaciones/{creada['id']}", json={"destinatario_id": "otro"})

    assert response.status_code == 200
    assert response.json()["contacto"]["email"] == "luis@unimodelo.edu.mx"


async def test_mongo_caido_devuelve_503_controlado(client, database, monkeypatch):
    from pymongo.errors import ServerSelectionTimeoutError

    async def falla(*args, **kwargs):
        raise ServerSelectionTimeoutError("mongo-service:27017: timed out")

    monkeypatch.setattr(type(database["notificaciones"]), "count_documents", falla)
    response = await client.get("/notificaciones")

    assert response.status_code == 503
    assert response.json()["dependencia"] == "mongodb"


# --- X-Request-Id ------------------------------------------------------------


async def test_x_request_id_se_propaga_a_usuarios_y_se_devuelve(client, users_api):
    response = await client.post(
        "/notificaciones", json=payload(), headers={"X-Request-Id": "abc-123"}
    )

    assert response.headers["x-request-id"] == "abc-123"
    llamada = users_api["usuario"].calls.last.request
    assert llamada.headers["x-request-id"] == "abc-123"


async def test_request_id_se_genera_si_no_viene(client):
    response = await client.get("/notificaciones")
    assert len(response.headers["x-request-id"]) == 36


# --- Eventos de Préstamos (degradación controlada) ---------------------------


EVENTO = {
    "evento": "prestamo_aprobado",
    "prestamo_id": "PREST-9",
    "usuario_id": USUARIO["id"],
    "activo_nombre": "Laptop Dell",
    "fecha_devolucion": "2099-01-10T10:00:00Z",
}


async def test_evento_crea_notificaciones_con_contacto_y_es_idempotente(client):
    primero = await client.post("/eventos/prestamos", json=EVENTO)
    segundo = await client.post("/eventos/prestamos", json=EVENTO)

    assert primero.status_code == 200
    notifs = primero.json()["notificaciones"]
    assert [n["tipo"] for n in notifs] == ["confirmacion_aprobacion", "recordatorio_devolucion"]
    assert notifs[0]["contacto"]["email"] == USUARIO["email"]
    assert [n["id"] for n in segundo.json()["notificaciones"]] == [n["id"] for n in notifs]


async def test_evento_con_usuarios_caido_se_guarda_degradado(client, users_api):
    users_api.get(f"/usuarios/{USUARIO['id']}").mock(side_effect=httpx.ConnectError("refused"))

    response = await client.post("/eventos/prestamos", json=EVENTO)

    assert response.status_code == 200
    body = response.json()
    assert body["contacto_pendiente"] is True
    assert all(n["contacto"] is None for n in body["notificaciones"])


async def test_evento_devuelto_cancela_recordatorios(client):
    await client.post("/eventos/prestamos", json=EVENTO)
    response = await client.post(
        "/eventos/prestamos", json={**EVENTO, "evento": "prestamo_devuelto"}
    )
    assert response.json()["canceladas"] == 1


# --- /health y /metrics ------------------------------------------------------


async def test_metrics_expone_http_negocio_y_dependencias(client, users_api):
    await client.post("/notificaciones", json=payload())
    users_api.get(f"/usuarios/{USUARIO['id']}").mock(side_effect=httpx.ReadTimeout("lento"))
    await client.post("/notificaciones", json=payload(codigo="TEST-002"))

    texto = (await client.get("/metrics")).text

    for metrica in (
        "http_requests_total",
        "http_request_duration_seconds_bucket",
        "http_response_size_bytes_bucket",
        "http_requests_in_progress",
        "notificaciones_creadas_total",
        "notificaciones_estado_total",
        'dependencia_requests_total{destino="usuarios",resultado="ok"}',
        'dependencia_requests_total{destino="usuarios",resultado="timeout"}',
        "dependencia_latencia_seconds_bucket",
    ):
        assert metrica in texto, metrica
    # /metrics no se mide a sí mismo.
    assert 'handler="/metrics"' not in texto


async def test_health_ok_y_503_sin_mongo(client, database, monkeypatch):
    async def ping_ok(*args, **kwargs):
        return {"ok": 1}

    monkeypatch.setattr(type(database), "command", ping_ok, raising=False)
    assert (await client.get("/health")).json() == {"status": "ok", "database": "ok"}

    from app import db

    db._database = None
    assert (await client.get("/health")).status_code == 503


async def test_logs_son_json_con_request_id(client, capsys):
    from app.observability import configure_logging

    configure_logging()
    await client.get(f"/notificaciones/{INEXISTENTE}", headers={"X-Request-Id": "log-1"})

    lineas = [json.loads(linea) for linea in capsys.readouterr().out.splitlines() if linea]
    evento = next(linea for linea in lineas if linea["message"] == "Recurso no encontrado")
    assert evento["level"] == "WARNING"
    assert evento["request_id"] == "log-1"
    assert evento["service"] == "notificaciones"
    assert {"timestamp", "status_code", "path"} <= evento.keys()

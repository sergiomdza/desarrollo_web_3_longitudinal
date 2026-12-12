"""Pruebas del X-Request-Id en el middleware y en los logs."""

import asyncio
import logging

from logging_config import ContextoRequestFilter, ContextoRequestMiddleware, request_id_actual


def _correr(encabezados):
    visto = {}
    enviados = []

    async def app(scope, receive, send):
        visto["request_id"] = request_id_actual()
        registro = logging.makeLogRecord({"msg": "x"})
        ContextoRequestFilter().filter(registro)
        visto["log"] = registro.request_id
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        enviados.append(message)

    scope = {"type": "http", "method": "GET", "path": "/", "headers": encabezados}
    asyncio.run(ContextoRequestMiddleware(app)(scope, receive, send))
    return visto, dict(enviados[0]["headers"])


def test_reutiliza_el_request_id_que_llega():
    visto, respuesta = _correr([(b"x-request-id", b"prestamos-42")])
    assert visto["request_id"] == "prestamos-42"
    assert visto["log"] == "prestamos-42"
    assert respuesta[b"x-request-id"] == b"prestamos-42"


def test_genera_uno_si_no_llega():
    visto, respuesta = _correr([])
    assert len(visto["request_id"]) == 32
    assert respuesta[b"x-request-id"] == visto["request_id"].encode()


def test_ignora_un_request_id_con_caracteres_raros():
    visto, _ = _correr([(b"x-request-id", b"<script>alert(1)</script>")])
    assert "<" not in visto["request_id"]


def test_fuera_de_una_request_no_hay_request_id():
    assert request_id_actual() is None

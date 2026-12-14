import asyncio
import json

import httpx
import pytest
from fastapi import HTTPException

from app.auditoria import registrar_auditoria


def test_registrar_auditoria_envia_un_evento_valido():
    received = {}

    def handler(request: httpx.Request) -> httpx.Response:
        received.update(json.loads(request.read()))
        return httpx.Response(201, json={"id": 1})

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(
            base_url="http://audits.test",
            transport=transport,
        ) as client:
            await registrar_auditoria(
                client,
                "Intento de crear notificación K6",
                usuario="usuario-k6",
            )

    asyncio.run(run())

    assert 0 < received["id"] < 2**63
    assert received["nombre"] == "Intento de crear notificación K6"
    assert received["usuario"] == "usuario-k6"
    assert received["fecha"].endswith("+00:00")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, json={"detail": "MongoDB no disponible"}),
        httpx.ConnectError("audits service unavailable"),
    ],
)
def test_falla_cerrado_con_503_si_auditoria_no_responde(response):
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(
            base_url="http://audits.test",
            transport=transport,
        ) as client:
            with pytest.raises(HTTPException) as error:
                await registrar_auditoria(client, "Intento de crear notificación")

        assert error.value.status_code == 503

    asyncio.run(run())

"""Contexto de cada request: X-Request-Id, method, path y hora de inicio.

Se reutiliza el X-Request-Id que llega o se genera uno; se guarda para que los logs y
las llamadas salientes lo incluyan solos, y se devuelve en la respuesta.
"""

import re
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders

from logging_config import request_context

# Lo que llega del cliente termina en los logs: solo se aceptan caracteres inofensivos.
_ID_VALIDO = re.compile(r"[A-Za-z0-9._-]{1,128}")


class RequestContextMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        recibido = Headers(scope=scope).get("x-request-id", "")
        request_id = recibido if _ID_VALIDO.fullmatch(recibido) else uuid.uuid4().hex

        async def enviar(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-Id"] = request_id
            await send(message)

        token = request_context.set(
            {
                "request_id": request_id,
                "method": scope["method"],
                "path": scope["path"],
                "start": time.perf_counter(),
            }
        )
        try:
            await self.app(scope, receive, enviar)
        finally:
            request_context.reset(token)

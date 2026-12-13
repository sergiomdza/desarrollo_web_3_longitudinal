"""Correlación de peticiones con X-Request-Id (responsable: Kevin).

- Si el cliente envía un X-Request-Id válido se conserva; si falta o no es
  válido se genera un UUID4. El valor final se devuelve en la respuesta.
- El identificador vive en un ``ContextVar``: cada petición (tarea asyncio) tiene
  su propia copia y AnyIO la copia al hilo que ejecuta los endpoints síncronos,
  por lo que peticiones concurrentes no mezclan IDs.
- Todo registro de log emitido durante la petición lleva el campo ``request_id``
  (fábrica de LogRecord), de modo que en Loki se filtra con
  ``{app="audits-api"} | json | request_id="<id>"``.

Es un middleware ASGI puro (no BaseHTTPMiddleware) para no alterar el streaming
ni el manejo de excepciones de FastAPI. Lo reutilizan también los simuladores.
"""

import logging
import os
import re
import time
from contextvars import ContextVar
from uuid import uuid4

ENCABEZADO = "X-Request-Id"
_ENCABEZADO_BYTES = ENCABEZADO.lower().encode("latin-1")
# Caracteres seguros para logs y encabezados: sin espacios, comillas ni saltos de línea.
PATRON_REQUEST_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$"
_PATRON = re.compile(PATRON_REQUEST_ID)

request_id_actual: ContextVar[str | None] = ContextVar("request_id", default=None)
_RUTAS_SIN_LOG = frozenset({"/health", "/metrics"})
# Logger propio: no se mezcla con los eventos de negocio del logger "app".
logger = logging.getLogger("correlacion")


def es_request_id_valido(valor: str | None) -> bool:
    return bool(valor) and _PATRON.fullmatch(valor) is not None


def nuevo_request_id() -> str:
    return str(uuid4())


def obtener_request_id() -> str | None:
    return request_id_actual.get()


def instalar_en_logs() -> None:
    """Agrega ``request_id`` a cada LogRecord creado dentro de una petición.

    Idempotente. No pasar ``request_id`` en ``extra``: el campo lo pone esta fábrica.
    """
    fabrica_actual = logging.getLogRecordFactory()
    if getattr(fabrica_actual, "_agrega_request_id", False):
        return

    def fabrica(*args, **kwargs):
        registro = fabrica_actual(*args, **kwargs)
        request_id = request_id_actual.get()
        if request_id is not None:
            registro.request_id = request_id
        return registro

    fabrica._agrega_request_id = True
    logging.setLogRecordFactory(fabrica)


class CorrelacionMiddleware:
    """Recibe/valida/genera X-Request-Id, lo expone en logs y lo devuelve."""

    def __init__(self, app, *, log_peticiones: bool | None = None):
        self.app = app
        if log_peticiones is None:
            log_peticiones = os.getenv("LOG_PETICIONES", "true").lower() not in {"0", "false", "no"}
        self.log_peticiones = log_peticiones

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        recibido = None
        for nombre, valor in scope.get("headers", []):
            if nombre == _ENCABEZADO_BYTES:
                recibido = valor.decode("latin-1")
                break
        if es_request_id_valido(recibido):
            request_id, origen = recibido, "recibido"
        else:
            request_id, origen = nuevo_request_id(), ("generado" if recibido is None else "reemplazado")

        token = request_id_actual.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        inicio = time.perf_counter()
        estado = {"status": 500, "iniciada": False}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                estado["status"] = mensaje["status"]
                estado["iniciada"] = True
                cabeceras = [(k, v) for k, v in mensaje.get("headers", []) if k.lower() != _ENCABEZADO_BYTES]
                cabeceras.append((_ENCABEZADO_BYTES, request_id.encode("latin-1")))
                mensaje = {**mensaje, "headers": cabeceras}
            await send(mensaje)

        try:
            await self.app(scope, receive, enviar)
        except Exception:
            # Error no controlado: un solo registro con causa, traceback y request_id.
            logger.exception("Error no controlado al atender la petición", extra={
                "method": scope.get("method"), "path": scope.get("path"), "status_code": 500,
            })
            if estado["iniciada"]:
                raise
            await enviar({"type": "http.response.start", "status": 500,
                          "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": b'{"detail":"Error interno del servidor"}'})
        finally:
            ruta = scope.get("path", "")
            if self.log_peticiones and ruta not in _RUTAS_SIN_LOG:
                plantilla = getattr(scope.get("route"), "path", None)
                nivel = logging.WARNING if estado["status"] >= 500 else logging.INFO
                logger.log(nivel, "Petición HTTP atendida", extra={
                    "method": scope.get("method"),
                    "path": ruta,
                    "ruta": plantilla,
                    "status_code": estado["status"],
                    "duracion_ms": round((time.perf_counter() - inicio) * 1000, 2),
                    "request_id_origen": origen,
                })
            request_id_actual.reset(token)

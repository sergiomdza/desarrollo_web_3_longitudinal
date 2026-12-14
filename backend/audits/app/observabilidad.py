"""Métricas de negocio y contexto de diagnóstico de Auditorías (responsable: Juan Felipe).

Se conservan las métricas HTTP de ``prometheus-fastapi-instrumentator`` (ver main.py).
Aquí solo se agregan métricas del dominio. Todas se registran UNA vez al importar este
módulo (Python lo cachea), así que importar la app desde las pruebas no las duplica.

Métricas
--------
``auditorias_eventos_registrados_total{modulo, accion}`` (Counter)
    Eventos NUEVOS confirmados en MongoDB. Se incrementa después de ``insert_one``
    exitoso, nunca antes. Un reintento idéntico (respuesta 200) NO cuenta aquí.
    Cardinalidad máxima: 9 combinaciones válidas (3 módulos x 3 acciones).

``auditorias_eventos_duplicados_total{modulo}`` (Counter)
    Reintentos idempotentes: el mismo ``id_evento`` con los mismos datos (respuesta 200).
    Indica emisores que reintentan (red lenta, timeouts del cliente). Máximo 3 series.

``auditorias_eventos_rechazados_total{motivo}`` (Counter)
    ``POST /auditorias`` que NO registró el evento, por motivo de un catálogo cerrado
    (``MOTIVOS_RECHAZO``). Máximo 9 series.

``auditorias_mongo_errores_total{operacion, tipo_error}`` (Counter)
    Excepciones de PyMongo atendidas por la API (todas las rutas). ``operacion`` y
    ``tipo_error`` vienen de catálogos cerrados. Máximo 5 x 7 = 35 series.

Nunca se usan como label: actor, IDs, request_id, URLs, mensajes de excepción ni tokens.
Auditorías no hace llamadas HTTP salientes: está exento de las métricas de dependencias
(docs/observabilidad.md, sección 5).
"""

import os

from prometheus_client import Counter

from app.models import Modulo

# ------------------------------------------------------------------ catálogos
MOTIVOS_RECHAZO = (
    "validacion",                    # 422: cuerpo inválido
    "no_autenticado",                # 401: sin token o token inválido
    "prohibido",                     # 403: sin permiso o actor/módulo distinto del token
    "conflicto_id_evento",           # 409: id_evento reutilizado con otros datos
    "persistencia_no_disponible",    # 503: MongoDB no respondió
    "autenticacion_no_disponible",   # 503: verificador JWT sin configurar
    "error_interno",                 # 500
    "otro_4xx",
    "otro_5xx",
)
_MOTIVO_POR_ESTADO = {401: "no_autenticado", 403: "prohibido", 409: "conflicto_id_evento", 422: "validacion"}

OPERACIONES_MONGO = ("registrar_evento", "listar_eventos", "obtener_evento", "crud_historico", "otra")
_OPERACION_POR_RUTA = {
    ("POST", "/auditorias"): "registrar_evento",
    ("GET", "/auditorias"): "listar_eventos",
    ("GET", "/auditorias/{id}"): "obtener_evento",
}

TIPOS_ERROR_MONGO = (
    "ServerSelectionTimeoutError", "NetworkTimeout", "AutoReconnect",
    "WaitQueueTimeoutError", "ExecutionTimeout", "OperationFailure", "CortocircuitoAbierto", "otro",
)

# Clave en request.state / scope["state"] para que un manejador indique el motivo exacto.
ESTADO_MOTIVO = "audits_motivo_rechazo"

# ------------------------------------------------------------------ métricas
EVENTOS_REGISTRADOS = Counter(
    "auditorias_eventos_registrados",
    "Eventos de auditoría nuevos confirmados en MongoDB, por módulo de origen y acción.",
    ["modulo", "accion"],
)
EVENTOS_DUPLICADOS = Counter(
    "auditorias_eventos_duplicados",
    "Reintentos idempotentes (mismo id_evento y mismos datos) respondidos con 200.",
    ["modulo"],
)
EVENTOS_RECHAZADOS = Counter(
    "auditorias_eventos_rechazados",
    "POST /auditorias que no registró el evento, por motivo acotado.",
    ["motivo"],
)
MONGO_ERRORES = Counter(
    "auditorias_mongo_errores",
    "Excepciones de MongoDB atendidas por la API, por operación y tipo de error.",
    ["operacion", "tipo_error"],
)

# Series en 0 desde el arranque: rate() y los paneles muestran 0 en lugar de "No data"
# y la alerta distingue "sin errores" de "sin métricas".
for _modulo in Modulo:
    EVENTOS_DUPLICADOS.labels(_modulo.value)
for _motivo in MOTIVOS_RECHAZO:
    EVENTOS_RECHAZADOS.labels(_motivo)


def evento_registrado(modulo, accion) -> None:
    """Llamar SOLO cuando el repositorio confirmó la inserción de un evento nuevo."""
    EVENTOS_REGISTRADOS.labels(str(modulo), str(accion)).inc()


def evento_duplicado(modulo) -> None:
    EVENTOS_DUPLICADOS.labels(str(modulo)).inc()


def motivo_por_estado(status: int, indicado: str | None = None) -> str | None:
    """Motivo acotado de un POST /auditorias fallido; None si no es un rechazo."""
    if status < 400:
        return None
    if indicado in MOTIVOS_RECHAZO:
        return indicado
    if status in _MOTIVO_POR_ESTADO:
        return _MOTIVO_POR_ESTADO[status]
    if status == 503:
        # Las únicas fuentes de 503 son MongoDB (marca ESTADO_MOTIVO) y el verificador JWT.
        return "autenticacion_no_disponible"
    if status == 500:
        return "error_interno"
    return "otro_5xx" if status >= 500 else "otro_4xx"


def operacion_mongo(method: str | None, ruta: str | None) -> str:
    if ruta and ruta.startswith("/legacy/"):
        return "crud_historico"
    return _OPERACION_POR_RUTA.get((method or "", ruta or ""), "otra")


def tipo_error_mongo(exc: BaseException) -> str:
    nombre = type(exc).__name__
    return nombre if nombre in TIPOS_ERROR_MONGO else "otro"


def registrar_error_mongo(operacion: str, tipo_error: str) -> None:
    MONGO_ERRORES.labels(operacion, tipo_error).inc()


def destino_mongo(uri: str | None = None) -> str:
    """Host(s):puerto de MongoDB SIN usuario, contraseña ni parámetros.

    Se analiza el texto (no se usa ``parse_uri``) para no resolver DNS SRV en un manejador
    de errores. Ejemplo: ``mongodb://u:p@mongo-service:27017/?authSource=admin`` ->
    ``mongo-service:27017``.
    """
    uri = os.getenv("MONGO_URI", "") if uri is None else uri
    if "://" not in uri:
        return "desconocido"
    resto = uri.split("://", 1)[1]
    hosts = resto.split("/", 1)[0].split("?", 1)[0]
    hosts = hosts.rsplit("@", 1)[-1]  # descarta credenciales
    return hosts or "desconocido"


class RechazosMiddleware:
    """Cuenta los ``POST /auditorias`` que no registraron el evento.

    ASGI puro (como CorrelacionMiddleware): no altera la respuesta. El motivo sale del
    código de estado final o de ``request.state.audits_motivo_rechazo`` cuando un
    manejador lo distingue (503 por MongoDB vs 503 por autenticación).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") != "/auditorias":
            await self.app(scope, receive, send)
            return

        estado = {"status": None}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                estado["status"] = mensaje["status"]
            await send(mensaje)

        try:
            await self.app(scope, receive, enviar)
        except Exception:
            if estado["status"] is None:
                estado["status"] = 500
            raise
        finally:
            indicado = scope.get("state", {}).get(ESTADO_MOTIVO)
            motivo = motivo_por_estado(estado["status"] or 500, indicado)
            if motivo is not None:
                EVENTOS_RECHAZADOS.labels(motivo).inc()

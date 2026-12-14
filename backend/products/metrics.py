"""Métricas del servicio en formato Prometheus.

HTTP (todas las requests que recibe el servicio):

- http_requests_total            (Counter)   labels: method, path
- http_responses_total           (Counter)   labels: path, status_code
- http_request_duration_seconds  (Histogram) labels: method, path
- http_response_size_bytes       (Histogram) labels: method, path

Negocio (catálogo de activos):

- catalogo_operaciones_total     (Counter)   labels: operacion, resultado
- activos_cambios_estado_total   (Counter)   labels: estado
- activos_por_estado             (Gauge)     labels: estado

Dependencias (llamadas salientes a Usuarios y Auditoría):

- dependencia_llamadas_total            (Counter)   labels: destino, resultado
- dependencia_llamada_duracion_seconds  (Histogram) labels: destino

Todos los labels tienen valores acotados (nunca IDs, emails ni códigos de
activo): cada combinación es una serie en Prometheus.

`path` es siempre la ruta PLANTILLA de FastAPI (por ejemplo
"/activos/{activo_id}"), nunca el ID real: así hay una serie por endpoint y no
una por activo. Las rutas que no existen se registran como "sin_ruta".

Uso en main.py (2 líneas):

    from metrics import instrumentar
    instrumentar(app)
"""

import logging
import threading
import time
from collections.abc import Iterable
from typing import Callable, Optional

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SIN_RUTA = "sin_ruta"

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total de requests HTTP recibidas.",
    ["method", "path"],
)

HTTP_RESPONSES = Counter(
    "http_responses_total",
    "Total de respuestas HTTP enviadas, por código de estado.",
    ["path", "status_code"],
)

HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "Tiempo que tarda el servicio en responder una request, en segundos.",
    ["method", "path"],
)

HTTP_RESPONSE_SIZE = Histogram(
    "http_response_size_bytes",
    "Tamaño del cuerpo de la respuesta, en bytes.",
    ["method", "path"],
    buckets=(100, 500, 1_000, 5_000, 10_000, 50_000, 100_000),
)

# --- Métricas de negocio ------------------------------------------------------

# operacion: crear | modificar | eliminar | cambiar_estado (la `accion` de Auditoría)
# resultado: ok            -> el cambio quedó guardado y auditado
#            sin_auditoria -> quedó guardado, pero Auditoría falló (modo degradado)
#            revertida     -> Auditoría falló y el cambio se deshizo (modo estricto)
#            conflicto     -> PATCH de estado a uno que ya tenía (409)
CATALOGO_OPERACIONES = Counter(
    "catalogo_operaciones_total",
    "Cambios al catálogo de activos, por operación y resultado.",
    ["operacion", "resultado"],
)

# estado: prestado (un préstamo) | libre (una devolución). Solo PATCH /estado.
ACTIVOS_CAMBIOS_ESTADO = Counter(
    "activos_cambios_estado_total",
    "Cambios de estado de activos hechos por Préstamos (prestado = préstamo, libre = devolución).",
    ["estado"],
)

# Foto del inventario: cuántos activos hay en cada estado en MongoDB. La
# actualiza un hilo cada INTERVALO_INVENTARIO_SEGUNDOS (ver iniciar_inventario).
# Las 2 réplicas leen el mismo Mongo: en Grafana se usa max(), no sum().
ACTIVOS_POR_ESTADO = Gauge(
    "activos_por_estado",
    "Activos del catálogo en cada estado (leído de MongoDB).",
    ["estado"],
)

# --- Métricas de dependencias -------------------------------------------------

# destino:   usuarios | auditoria
# resultado: ok | token_invalido (Usuarios respondió que el token no sirve) |
#            timeout | sin_conexion | respuesta_invalida
# Se cuenta CADA intento HTTP: si Auditoría se reintenta 3 veces, son 3 llamadas.
DEPENDENCIA_LLAMADAS = Counter(
    "dependencia_llamadas_total",
    "Llamadas HTTP salientes a otros servicios, por destino y resultado.",
    ["destino", "resultado"],
)

# Buckets hasta 5 s: los timeouts son de 2 s (Auditoría) y 3 s (Usuarios), así
# que una dependencia lenta se ve claramente en los buckets altos.
DEPENDENCIA_DURACION = Histogram(
    "dependencia_llamada_duracion_seconds",
    "Duración de cada llamada HTTP saliente a otro servicio, en segundos.",
    ["destino"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5),
)

logger = logging.getLogger("categorias_ubicaciones")


def registrar_operacion(operacion: str, resultado: str) -> None:
    CATALOGO_OPERACIONES.labels(operacion=operacion, resultado=resultado).inc()


def registrar_cambio_estado(estado: str) -> None:
    ACTIVOS_CAMBIOS_ESTADO.labels(estado=estado).inc()


def registrar_llamada(destino: str, resultado: str, segundos: float) -> None:
    """Cuenta una llamada saliente y su duración (la llaman los clientes HTTP)."""
    DEPENDENCIA_LLAMADAS.labels(destino=destino, resultado=resultado).inc()
    DEPENDENCIA_DURACION.labels(destino=destino).observe(segundos)


def actualizar_inventario(conteos: Optional[dict[str, int]], estados: Iterable[str]) -> None:
    """Pone el gauge activos_por_estado; sin conteos (Mongo caído) lo deja vacío."""
    if conteos is None:
        ACTIVOS_POR_ESTADO.clear()  # mejor "sin datos" que un número viejo
        return
    for estado in estados:
        ACTIVOS_POR_ESTADO.labels(estado=estado).set(conteos.get(estado, 0))


INTERVALO_INVENTARIO_SEGUNDOS = 15  # igual que el scrape_interval de Prometheus


def iniciar_inventario(
    contar: Callable[[], dict[str, int]],
    estados: Iterable[str],
    intervalo: float = INTERVALO_INVENTARIO_SEGUNDOS,
) -> threading.Event:
    """Arranca un hilo que actualiza activos_por_estado cada `intervalo` segundos.

    Se hace en segundo plano y no al momento del scrape: si Mongo no responde,
    /metrics tardaría lo que el timeout de Mongo (3 s) y Prometheus marcaría
    el pod como caído. Regresa un Event: al hacerle set() el hilo termina.
    """
    estados = list(estados)
    detener = threading.Event()

    def ciclo() -> None:
        mongo_fallando = False
        while not detener.is_set():
            try:
                conteos: Optional[dict[str, int]] = contar()
                mongo_fallando = False
            except Exception as exc:  # noqa: BLE001 - el hilo no debe morir nunca
                conteos = None
                if not mongo_fallando:  # un solo log por racha de fallas, no cada 15 s
                    logger.warning(
                        "No se pudo leer el inventario para las métricas",
                        extra={"error_type": type(exc).__name__},
                    )
                mongo_fallando = True
            actualizar_inventario(conteos, estados)
            detener.wait(intervalo)

    threading.Thread(target=ciclo, name="metricas-inventario", daemon=True).start()
    return detener


def _ruta_plantilla(app: ASGIApp, scope: Scope) -> str:
    """Devuelve la ruta plantilla que atiende la request, o "sin_ruta"."""
    for route in getattr(app, "routes", []):
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return route.path
    return SIN_RUTA


class MetricsMiddleware:
    """Middleware ASGI que mide cada request: conteo, status, duración y bytes."""

    def __init__(self, app: ASGIApp, routes_app: FastAPI) -> None:
        self.app = app
        # La app de FastAPI, para buscar la ruta plantilla en sus rutas.
        self.routes_app = routes_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope["method"]
        path = _ruta_plantilla(self.routes_app, scope)
        HTTP_REQUESTS.labels(method=method, path=path).inc()

        status_code = 500  # si la app revienta sin responder, cuenta como 500
        response_size = 0
        inicio = time.perf_counter()

        async def send_y_medir(message: Message) -> None:
            nonlocal status_code, response_size
            if message["type"] == "http.response.start":
                status_code = message["status"]
            elif message["type"] == "http.response.body":
                response_size += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, send_y_medir)
        finally:
            HTTP_REQUEST_DURATION.labels(method=method, path=path).observe(
                time.perf_counter() - inicio
            )
            HTTP_RESPONSE_SIZE.labels(method=method, path=path).observe(response_size)
            HTTP_RESPONSES.labels(path=path, status_code=str(status_code)).inc()


def metrics_endpoint(request: Request) -> Response:
    """GET /metrics: todas las métricas en el formato de texto de Prometheus."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def instrumentar(app: FastAPI) -> None:
    """Registra el middleware de métricas y la ruta /metrics en la app."""
    app.add_middleware(MetricsMiddleware, routes_app=app)
    app.add_route("/metrics", metrics_endpoint, methods=["GET"], include_in_schema=False)

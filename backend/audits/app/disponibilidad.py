"""Cortocircuito ante MongoDB no disponible (Emiliano, hallazgo de la prueba con Mongo caído).

pymongo es síncrono: cada petición de negocio ocupa un hilo del threadpool de FastAPI
hasta ``MONGO_TIMEOUT_MS``. Con MongoDB caído y tráfico sostenido (emisores que
reintentan) los hilos se agotaban, las peticiones hacían cola y el cliente veía
timeouts en lugar del 503 controlado.

Tras una falla de CONECTIVIDAD, durante ``MONGO_CORTE_S`` segundos (5 por defecto; 0 lo
desactiva) las rutas de negocio responden 503 de inmediato, desde una dependencia
``async`` que no ocupa hilos. Al vencer el plazo, la siguiente petición vuelve a probar
MongoDB: si responde, el servicio sigue normal; si no, el plazo se renueva.
Un error de datos u operación (``OperationFailure``) no abre el cortocircuito.

Tampoco lo abren ``NetworkTimeout`` (subclase de ``AutoReconnect``) ni
``WaitQueueTimeoutError``: significan que MongoDB responde LENTO o que el pool está
lleno, no que esté caído. En la prueba de estrés del 13-dic, a ~350 rps unos pocos
``NetworkTimeout`` por minuto abrían el corte y lo convertían en miles de 503
(amplificación); con MongoDB caído el driver lanza ``ServerSelectionTimeoutError``.
"""

import os
import threading
import time

from pymongo.errors import (
    AutoReconnect,
    NetworkTimeout,
    ServerSelectionTimeoutError,
    WaitQueueTimeoutError,
)

_CONECTIVIDAD = (ServerSelectionTimeoutError, AutoReconnect)
_LENTITUD = (NetworkTimeout, WaitQueueTimeoutError)  # sobrecarga, no caída


class CortocircuitoAbierto(ServerSelectionTimeoutError):
    """Respuesta inmediata mientras MongoDB se considera no disponible."""


def _segundos() -> float:
    valor = float(os.getenv("MONGO_CORTE_S", "5"))
    if not 0 <= valor <= 60:
        raise RuntimeError("MONGO_CORTE_S debe estar entre 0 y 60")
    return valor


class Cortocircuito:
    def __init__(self, segundos: float | None = None):
        self.segundos = _segundos() if segundos is None else segundos
        self._hasta = 0.0
        self._lock = threading.Lock()

    def registrar_falla(self, exc: BaseException) -> None:
        if self.segundos <= 0 or isinstance(exc, CortocircuitoAbierto):
            return
        if isinstance(exc, _CONECTIVIDAD) and not isinstance(exc, _LENTITUD):
            with self._lock:
                self._hasta = time.monotonic() + self.segundos

    def abierto(self) -> bool:
        return time.monotonic() < self._hasta

    def restablecer(self) -> None:
        with self._lock:
            self._hasta = 0.0


mongo = Cortocircuito()


async def exigir_mongo_disponible() -> None:
    """Dependencia de las rutas de negocio: falla rápido mientras el corte está abierto."""
    if mongo.abierto():
        raise CortocircuitoAbierto(
            f"MongoDB no respondió recientemente; se reintentará en menos de {mongo.segundos:g} s"
        )

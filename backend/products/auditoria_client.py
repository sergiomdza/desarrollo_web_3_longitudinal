"""Cliente HTTP hacia Auditoría (Equipo 1): POST {AUDITORIA_URL}/auditorias."""

import json
import logging
import os
import secrets
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from logging_config import request_id_actual
from metrics import registrar_llamada

AUDITORIA_URL = os.environ.get("AUDITORIA_URL", "http://audits-service:8001").rstrip("/")
AUDITORIA_TIMEOUT_SEGUNDOS = float(os.environ.get("AUDITORIA_TIMEOUT_SEGUNDOS", "2"))
AUDITORIA_REINTENTOS = int(os.environ.get("AUDITORIA_REINTENTOS", "2"))
AUDITORIA_MODO = os.environ.get("AUDITORIA_MODO", "estricto").strip().lower()

ESPERA_BASE_SEGUNDOS = 0.2
DESTINO = "auditoria"
MODULO = "productos"

logger = logging.getLogger("categorias_ubicaciones")


class AuditoriaNoDisponible(Exception):
    """Auditoría no registró el evento; `status_code` es lo que responde nuestra API."""

    def __init__(self, motivo: str, status_code: int, detalle: str, reintentable: bool):
        super().__init__(detalle)
        self.motivo = motivo
        self.status_code = status_code
        self.detalle = detalle[:300]
        self.reintentable = reintentable
        self.intentos = 0
        self.duracion_ms = 0.0


def _nuevo_id() -> int:
    return time.time_ns() // 1000 * 1000 + secrets.randbelow(1000)


def construir_evento(accion: str, activo: dict[str, Any], usuario: str) -> dict[str, Any]:
    return {
        "id": _nuevo_id(),
        "nombre": f"{MODULO}.{accion}",
        "usuario": usuario,
        "fecha": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "accion": accion,
        "modulo": MODULO,
        "detalle": activo,
    }


def _timeout() -> AuditoriaNoDisponible:
    return AuditoriaNoDisponible(
        "timeout", 504, f"Auditoría no respondió en {AUDITORIA_TIMEOUT_SEGUNDOS} s", reintentable=True
    )


def _sin_conexion(causa: Any) -> AuditoriaNoDisponible:
    return AuditoriaNoDisponible(
        "sin_conexion", 503, f"Sin conexión con Auditoría: {causa}", reintentable=True
    )


def _enviar_una_vez(evento: dict[str, Any]) -> None:
    """Un intento HTTP; cuenta su resultado y duración en las métricas de dependencias."""
    inicio = time.perf_counter()
    resultado = "respuesta_invalida"  # si algo inesperado revienta, no cuenta como ok
    try:
        _post(evento)
        resultado = "ok"
    except AuditoriaNoDisponible as exc:
        resultado = exc.motivo
        raise
    finally:
        registrar_llamada(DESTINO, resultado, time.perf_counter() - inicio)


def _post(evento: dict[str, Any]) -> None:
    encabezados = {"Content-Type": "application/json", "Accept": "application/json"}
    request_id = request_id_actual()
    if request_id:
        encabezados["X-Request-Id"] = request_id

    peticion = urllib.request.Request(
        f"{AUDITORIA_URL}/auditorias",
        data=json.dumps(evento, ensure_ascii=False, default=str).encode("utf-8"),
        method="POST",
        headers=encabezados,
    )
    try:
        with urllib.request.urlopen(peticion, timeout=AUDITORIA_TIMEOUT_SEGUNDOS):
            return
    except urllib.error.HTTPError as exc:
        # 409: el mismo evento (mismo id) ya llegó en un intento anterior
        if exc.code == 409:
            return
        raise AuditoriaNoDisponible(
            "respuesta_invalida", 502, f"Auditoría respondió {exc.code}", reintentable=exc.code >= 500
        ) from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise _timeout() from None
        raise _sin_conexion(exc.reason) from None
    except (TimeoutError, socket.timeout):
        raise _timeout() from None
    except OSError as exc:
        raise _sin_conexion(exc) from None


def registrar(accion: str, activo: dict[str, Any], usuario: str) -> None:
    """Manda el evento con reintentos; lanza AuditoriaNoDisponible si no se pudo."""
    evento = construir_evento(accion, activo, usuario)
    inicio = time.perf_counter()
    intentos = 0

    while True:
        intentos += 1
        try:
            _enviar_una_vez(evento)
            break
        except AuditoriaNoDisponible as exc:
            if not exc.reintentable or intentos > AUDITORIA_REINTENTOS:
                exc.intentos = intentos
                exc.duracion_ms = round((time.perf_counter() - inicio) * 1000, 2)
                raise
            logger.warning(
                "Reintentando llamada a Auditoría",
                extra={"destino": DESTINO, "accion": accion, "intento": intentos, "motivo": exc.motivo},
            )
            time.sleep(ESPERA_BASE_SEGUNDOS * 2 ** (intentos - 1))

    logger.info(
        "Auditoría registrada",
        extra={
            "destino": DESTINO,
            "accion": accion,
            "intentos": intentos,
            "duracion_llamada_ms": round((time.perf_counter() - inicio) * 1000, 2),
        },
    )

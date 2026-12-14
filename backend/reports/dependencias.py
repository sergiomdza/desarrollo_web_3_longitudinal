"""Cliente HTTP de los módulos de los que depende Reportes.

Toda llamada saliente del servicio pasa por `_get`, así que aquí se garantiza que:
- tiene timeout explícito de conexión y de lectura;
- propaga X-Request-Id (los logs de ambos servicios comparten identificador);
- se mide (contador por destino y resultado, histograma de latencia);
- se reintenta con espera creciente. Solo hacemos GET, que es seguro repetir;
- si falla, deja UN log ERROR con la causa y el destino, y lanza DependenciaError,
  que errors.py traduce a 502, 503 o 504.
"""

import logging
import time

import httpx

import config
from logging_config import request_id_actual
from metrics import registrar_llamada

logger = logging.getLogger("reportes.dependencias")

PRESTAMOS = "prestamos"
CATEGORIAS = "categorias"
USUARIOS = "usuarios"

cliente = httpx.Client(
    timeout=httpx.Timeout(config.DEP_TIMEOUT_LECTURA, connect=config.DEP_TIMEOUT_CONEXION),
    limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
)


class DependenciaError(Exception):
    """Una dependencia falló; `status_code` es lo que responde nuestra API."""

    def __init__(self, dependencia: str, motivo: str, status_code: int, causa: str):
        super().__init__(f"{dependencia}: {motivo} ({causa})")
        self.dependencia = dependencia
        self.motivo = motivo
        self.status_code = status_code
        self.causa = causa


class AccesoRechazado(Exception):
    """La dependencia respondió 401/403: está sana, el problema es el token del cliente."""

    def __init__(self, dependencia: str, status_code: int):
        super().__init__(f"{dependencia} respondió {status_code}")
        self.dependencia = dependencia
        self.status_code = status_code


def _intento(destino: str, url: str, headers: dict[str, str]):
    """Hace una sola llamada y clasifica su resultado para las métricas."""
    inicio = time.perf_counter()
    resultado = "error"
    try:
        try:
            respuesta = cliente.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            resultado = "timeout"
            raise DependenciaError(destino, resultado, 504, type(exc).__name__) from exc
        except httpx.HTTPError as exc:
            resultado = "sin_conexion"
            raise DependenciaError(destino, resultado, 503, f"{type(exc).__name__}: {exc}") from exc

        if respuesta.status_code in (401, 403):
            resultado = "acceso_rechazado"
            raise AccesoRechazado(destino, respuesta.status_code)
        if respuesta.status_code != 200:
            resultado = "respuesta_invalida"
            raise DependenciaError(destino, resultado, 502, f"respondió HTTP {respuesta.status_code}")
        try:
            datos = respuesta.json()
        except ValueError as exc:
            resultado = "respuesta_invalida"
            raise DependenciaError(destino, resultado, 502, "la respuesta no es JSON") from exc
        resultado = "ok"
        return datos
    finally:
        registrar_llamada(destino, resultado, time.perf_counter() - inicio)


def _get(destino: str, url: str, token: str):
    headers = {"Cookie": f'access_token="Bearer {token}"', "Accept": "application/json"}
    if request_id := request_id_actual():
        headers["X-Request-Id"] = request_id

    inicio = time.perf_counter()
    for intento in range(1, config.DEP_INTENTOS + 1):
        try:
            datos = _intento(destino, url, headers)
            logger.info(
                "Llamada a dependencia completada",
                extra={
                    "destino": destino,
                    "intentos": intento,
                    "duracion_llamada_ms": round((time.perf_counter() - inicio) * 1000, 2),
                },
            )
            return datos
        except DependenciaError as exc:
            transcurrido = time.perf_counter() - inicio
            espera = config.DEP_ESPERA_BASE * 2 ** (intento - 1)
            agotado = intento == config.DEP_INTENTOS or transcurrido + espera > config.DEP_PRESUPUESTO
            logger.log(
                logging.ERROR if agotado else logging.WARNING,
                "Dependencia no disponible" if agotado else "Reintentando llamada a dependencia",
                extra={
                    "destino": destino,
                    "motivo": exc.motivo,
                    "error": exc.causa,
                    "intentos": intento,
                    "duracion_llamada_ms": round(transcurrido * 1000, 2),
                },
            )
            if agotado:
                raise
            time.sleep(espera)


def _lista(destino: str, datos) -> list[dict]:
    """El contrato de ambos listados es un arreglo de objetos; otra cosa es un 502."""
    if not isinstance(datos, list) or not all(isinstance(d, dict) for d in datos):
        logger.error(
            "La dependencia no respetó su contrato",
            extra={"destino": destino, "motivo": "respuesta_invalida", "error": "se esperaba una lista"},
        )
        raise DependenciaError(destino, "respuesta_invalida", 502, "se esperaba una lista de objetos")
    return datos


def obtener_prestamos(token: str) -> list[dict]:
    return _lista(PRESTAMOS, _get(PRESTAMOS, f"{config.PRESTAMOS_URL}/requests", token))


def obtener_activos(token: str) -> list[dict]:
    return _lista(CATEGORIAS, _get(CATEGORIAS, f"{config.CATEGORIAS_URL}/activos", token))


def validar_token(token: str) -> dict:
    """Pregunta a Usuarios de quién es el token. Lanza AccesoRechazado si no es válido."""
    datos = _get(USUARIOS, f"{config.USUARIOS_URL}/auth/validate", token)
    if not isinstance(datos, dict) or not datos.get("email"):
        raise DependenciaError(USUARIOS, "respuesta_invalida", 502, "respuesta sin email")
    return datos

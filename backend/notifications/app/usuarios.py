"""Cliente del módulo de Usuarios & Autenticación (Equipo 5).

Notificaciones consume Usuarios para obtener los datos de contacto
(nombre y email) del destinatario: GET {USERS_SERVICE_URL}/usuarios/{id}.

Reglas de resiliencia (Proyecto Final, sección 3.2):
- Timeout explícito en cada intento (USERS_TIMEOUT_SECONDS).
- Reintentos con espera creciente (0.2 s, 0.4 s, ...) y número limitado
  (USERS_MAX_RETRIES). Solo se reintenta porque la operación es un GET
  (segura de repetir) y solo ante fallas transitorias: no se pudo conectar
  o Usuarios respondió 502/503/504. Un timeout NO se reintenta: si Usuarios
  ya tardó demasiado, reintentar solo alargaría la espera del cliente.
- Propaga X-Request-Id para correlacionar logs de ambos servicios.
- Caché corta (USERS_CACHE_SECONDS, 60 s): el contacto de un usuario ya
  consultado se reutiliza. Reduce la latencia de las escrituras y la carga
  sobre Usuarios (mejora encontrada con la prueba de carga). Solo se guardan
  respuestas exitosas: un 404 o una falla nunca se cachean.
- Cada llamada deja métrica (contador por destino y resultado + histograma
  de latencia) y, si falla, un log ERROR con la causa y el destino.
"""

import asyncio
import logging
import os
from time import monotonic, perf_counter

import httpx

from app.observability import (
    DEPENDENCY_CACHE,
    DEPENDENCY_LATENCY,
    DEPENDENCY_REQUESTS,
    DEPENDENCY_RETRIES,
    current_request_id,
)

logger = logging.getLogger("notificaciones.usuarios")

DESTINO = "usuarios"
REINTENTABLES = {502, 503, 504}


class UsuarioNoEncontrado(Exception):
    """Usuarios respondió 404: el destinatario no existe."""

    def __init__(self, user_id: str):
        super().__init__(f"El usuario '{user_id}' no existe en Usuarios.")
        self.user_id = user_id


class DependenciaError(Exception):
    """La dependencia no respondió, tardó demasiado o respondió mal.

    status_code es el código que devuelve NUESTRA API:
      504 -> la dependencia tardó más que el timeout
      503 -> no se pudo conectar (servicio caído / sin réplicas)
      502 -> respondió, pero con un error o una respuesta inválida
    """

    def __init__(self, status_code: int, causa: str, resultado: str):
        super().__init__(causa)
        self.status_code = status_code
        self.causa = causa
        self.resultado = resultado
        self.destino = DESTINO


def _config() -> tuple[str, float, int, float]:
    base_url = os.getenv("USERS_SERVICE_URL", "").rstrip("/")
    if not base_url:
        raise RuntimeError(
            "La variable de entorno 'USERS_SERVICE_URL' es obligatoria."
        )
    timeout = float(os.getenv("USERS_TIMEOUT_SECONDS", "1.5"))
    max_retries = int(os.getenv("USERS_MAX_RETRIES", "2"))
    backoff = float(os.getenv("USERS_BACKOFF_SECONDS", "0.2"))
    return base_url, timeout, max_retries, backoff


_client: httpx.AsyncClient | None = None

# user_id -> (expira_en, contacto)
_cache: dict[str, tuple[float, dict]] = {}
CACHE_MAX = 5000


def limpiar_cache() -> None:
    _cache.clear()


def _cache_get(user_id: str) -> dict | None:
    entrada = _cache.get(user_id)
    if entrada and entrada[0] > monotonic():
        return entrada[1]
    _cache.pop(user_id, None)
    return None


def _cache_put(user_id: str, contacto: dict) -> None:
    ttl = float(os.getenv("USERS_CACHE_SECONDS", "60"))
    if ttl <= 0:
        return
    if len(_cache) >= CACHE_MAX:
        _cache.clear()
    _cache[user_id] = (monotonic() + ttl, contacto)


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _, timeout, _, _ = _config()
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


def _registrar(resultado: str, inicio: float) -> None:
    DEPENDENCY_REQUESTS.labels(DESTINO, resultado).inc()
    DEPENDENCY_LATENCY.labels(DESTINO).observe(perf_counter() - inicio)


async def obtener_contacto(user_id: str) -> dict:
    """Devuelve {"nombre", "email"} del usuario o lanza una excepción."""
    base_url, timeout, max_retries, backoff = _config()

    contacto = _cache_get(user_id)
    if contacto is not None:
        DEPENDENCY_CACHE.labels(DESTINO, "hit").inc()
        return contacto
    DEPENDENCY_CACHE.labels(DESTINO, "miss").inc()

    url = f"{base_url}/usuarios/{user_id}"
    headers = {"X-Request-Id": current_request_id()}
    client = get_client()

    intento = 0
    while True:
        intento += 1
        inicio = perf_counter()
        error: DependenciaError | None = None

        try:
            response = await client.get(url, headers=headers, timeout=timeout)
        except httpx.TimeoutException as exc:
            _registrar("timeout", inicio)
            error = DependenciaError(
                504,
                f"Usuarios no respondió en {timeout} s ({type(exc).__name__}).",
                "timeout",
            )
        except httpx.TransportError as exc:
            _registrar("error_conexion", inicio)
            error = DependenciaError(
                503,
                f"No se pudo conectar con Usuarios ({type(exc).__name__}: {exc}).",
                "error_conexion",
            )
        else:
            if response.status_code == 200:
                try:
                    data = response.json()
                    contacto = {
                        "nombre": f"{data['nombre']} {data['apellido']}".strip(),
                        "email": data["email"],
                    }
                except (ValueError, KeyError, TypeError) as exc:
                    _registrar("respuesta_invalida", inicio)
                    error = DependenciaError(
                        502,
                        f"Usuarios devolvió una respuesta inválida ({exc!r}).",
                        "respuesta_invalida",
                    )
                else:
                    _registrar("ok", inicio)
                    _cache_put(user_id, contacto)
                    return contacto
            elif response.status_code == 404:
                _registrar("no_encontrado", inicio)
                raise UsuarioNoEncontrado(user_id)
            else:
                _registrar("error_http", inicio)
                error = DependenciaError(
                    502,
                    f"Usuarios respondió HTTP {response.status_code}.",
                    "error_http",
                )
                error.http_status = response.status_code

        reintentable = error.resultado == "error_conexion" or (
            error.resultado == "error_http"
            and getattr(error, "http_status", None) in REINTENTABLES
        )

        if reintentable and intento <= max_retries:
            espera = backoff * (2 ** (intento - 1))
            DEPENDENCY_RETRIES.labels(DESTINO).inc()
            logger.warning(
                "Reintentando llamada a dependencia",
                extra={
                    "destino": DESTINO,
                    "intento": intento,
                    "espera_s": espera,
                    "causa": error.causa,
                },
            )
            await asyncio.sleep(espera)
            continue

        logger.error(
            "Fallo la llamada a dependencia",
            extra={
                "destino": DESTINO,
                "operacion": "GET /usuarios/{user_id}",
                "user_id": user_id,
                "intentos": intento,
                "resultado": error.resultado,
                "causa": error.causa,
            },
        )
        raise error

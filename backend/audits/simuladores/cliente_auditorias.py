"""Cliente HTTP de los emisores simulados hacia POST /auditorias.

Reglas de reintento (extra del documento, acreditado SOLO para estos simuladores):
- Número limitado: 1 intento + ``reintentos`` (máximo 5) y cada intento con timeout.
- Espera creciente: base * 2^(n-1) con tope y jitter, usando ``asyncio.sleep``
  (no bloquea el event loop).
- Solo se repite lo que es seguro: timeout, error de red/DNS y 429/500/502/503/504.
  El cuerpo se serializa UNA vez: mismo id_evento y misma fecha en cada intento,
  por lo que Auditorías devuelve 200 si un intento previo sí quedó guardado.
- 400/401/403/404/409/422 nunca se reintentan: repetirlos no cambia el resultado.
"""

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from app.correlacion import ENCABEZADO, nuevo_request_id, obtener_request_id
from simuladores.configuracion import ConfigSimulador

logger = logging.getLogger("simulador")
ESTADOS_REINTENTABLES = frozenset({429, 500, 502, 503, 504})


@dataclass
class ResultadoEntrega:
    entregado: bool
    intentos: int
    destino: str
    estado_http: int | None = None
    respuesta: dict | None = None
    error: str | None = None          # timeout | conexion | http_5xx | rechazo
    causa: str | None = None
    reintentable: bool = False
    esperas_s: list[float] = field(default_factory=list)

    @property
    def nuevo(self) -> bool:
        return self.estado_http == 201


class ClienteAuditorias:
    def __init__(self, config: ConfigSimulador, transport: httpx.AsyncBaseTransport | None = None,
                 dormir=asyncio.sleep, aleatorio: random.Random | None = None):
        self.config = config
        self.url = f"{config.auditorias_url}/auditorias"
        partes = urlsplit(self.url)
        self.destino = f"{partes.scheme}://{partes.netloc}{partes.path}"   # sin credenciales ni query
        self._dormir = dormir
        self._aleatorio = aleatorio or random.Random()
        self._http = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(connect=config.timeout_conexion_s, read=config.timeout_lectura_s,
                                  write=config.timeout_lectura_s, pool=config.timeout_conexion_s),
            follow_redirects=False,
        )

    async def cerrar(self):
        await self._http.aclose()

    def espera(self, reintento: int) -> float:
        tope = min(self.config.espera_max_s, self.config.espera_base_s * (2 ** (reintento - 1)))
        return round(tope * (0.5 + self._aleatorio.random() / 2), 3)   # "equal jitter"

    async def entregar(self, evento: dict, token: str) -> ResultadoEntrega:
        cuerpo = json.dumps(evento, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        request_id = obtener_request_id() or nuevo_request_id()
        cabeceras = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            ENCABEZADO: request_id,
        }
        resultado = ResultadoEntrega(entregado=False, intentos=0, destino=self.destino)
        contexto = {"destino": self.destino, "id_evento": evento.get("id_evento"),
                    "modulo": evento.get("modulo"), "accion": evento.get("accion")}
        ultima_excepcion = None
        total = 1 + self.config.reintentos
        for intento in range(1, total + 1):
            resultado.intentos = intento
            inicio = time.perf_counter()
            try:
                respuesta = await self._http.post(self.url, content=cuerpo, headers=cabeceras)
            except httpx.TimeoutException as exc:
                ultima_excepcion = exc
                resultado.error, resultado.causa, resultado.estado_http = "timeout", f"{type(exc).__name__}: tiempo de espera agotado", None
            except httpx.TransportError as exc:
                ultima_excepcion = exc
                resultado.error, resultado.causa, resultado.estado_http = "conexion", f"{type(exc).__name__}: {exc}"[:300], None
            else:
                ultima_excepcion = None
                duracion_ms = round((time.perf_counter() - inicio) * 1000, 2)
                resultado.estado_http = respuesta.status_code
                resultado.respuesta = _json(respuesta)
                if respuesta.status_code in (200, 201):
                    resultado.entregado, resultado.error, resultado.causa = True, None, None
                    logger.info("Evento entregado a Auditorías", extra={
                        **contexto, "estado_http": respuesta.status_code, "intentos": intento,
                        "duracion_ms": duracion_ms, "auditoria_id": (resultado.respuesta or {}).get("id"),
                        "nuevo": respuesta.status_code == 201,
                    })
                    return resultado
                detalle = (resultado.respuesta or {}).get("detail")
                if respuesta.status_code not in ESTADOS_REINTENTABLES:
                    resultado.error = "rechazo"
                    resultado.causa = f"Auditorías respondió {respuesta.status_code}: {str(detalle)[:300]}"
                    resultado.reintentable = False
                    logger.error("Auditorías rechazó el evento; no se reintenta", extra={
                        **contexto, "estado_http": respuesta.status_code, "intentos": intento, "causa": resultado.causa,
                    })
                    return resultado
                resultado.error = "http_5xx"
                resultado.causa = f"Auditorías respondió {respuesta.status_code}: {str(detalle)[:300]}"

            resultado.reintentable = True
            if intento < total:
                espera = self.espera(intento)
                resultado.esperas_s.append(espera)
                logger.warning("Intento de entrega a Auditorías fallido; se reintentará", extra={
                    **contexto, "intento": intento, "intentos_maximos": total, "causa": resultado.causa,
                    "estado_http": resultado.estado_http, "espera_s": espera,
                })
                await self._dormir(espera)

        logger.error(
            "Auditorías no disponible: evento NO entregado tras reintentos limitados",
            exc_info=ultima_excepcion,
            extra={**contexto, "intentos": resultado.intentos, "causa": resultado.causa,
                   "tipo_falla": resultado.error, "estado_http": resultado.estado_http},
        )
        return resultado


def _json(respuesta: httpx.Response):
    try:
        datos = respuesta.json()
    except ValueError:
        return None
    return datos if isinstance(datos, dict) else None

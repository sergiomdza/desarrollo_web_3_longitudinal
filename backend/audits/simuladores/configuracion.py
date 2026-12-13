"""Configuración de un emisor simulado, solo por variables de entorno.

    SIMULADOR_MODULO          usuarios | productos | prestamos   (obligatoria)
    AUDITORIAS_URL            URL base de Auditorías (obligatoria, sin valor por defecto).
                              En Kind: http://audits-service.proyecto-final.svc.cluster.local:8001
    AUDITORIAS_TIMEOUT_CONEXION_S  0.1..10  (por defecto 2)
    AUDITORIAS_TIMEOUT_LECTURA_S   0.1..30  (por defecto 5)
    SIMULADOR_REINTENTOS      reintentos además del primer intento, 0..5 (por defecto 3)
    SIMULADOR_ESPERA_BASE_S   espera del primer reintento, 0..5 (por defecto 0.25; se duplica)
    SIMULADOR_ESPERA_MAX_S    tope de cada espera, 0..10 (por defecto 2)
    SIMULADOR_TOKENS_FILE     JSON {"actor_id": "token"} montado desde un Secret, o
    SIMULADOR_TOKENS_JSON     el mismo JSON en una variable (solo pruebas locales)
    SIMULADOR_SEMILLA         entero para datos deterministas (por defecto 1)
"""

import json
import os
from dataclasses import dataclass, field

from app.models import Modulo


class ConfiguracionInvalida(ValueError):
    pass


@dataclass(frozen=True)
class ConfigSimulador:
    modulo: Modulo
    auditorias_url: str
    tokens: dict[str, str] = field(repr=False)
    timeout_conexion_s: float = 2.0
    timeout_lectura_s: float = 5.0
    reintentos: int = 3
    espera_base_s: float = 0.25
    espera_max_s: float = 2.0
    semilla: int = 1

    @property
    def servicio(self) -> str:
        return f"simulador-{self.modulo.value}"


def _numero(env, nombre, defecto, minimo, maximo, tipo=float):
    texto = env.get(nombre, "")
    if texto == "":
        return defecto
    try:
        valor = tipo(texto)
    except ValueError:
        raise ConfiguracionInvalida(f"{nombre} no es un número válido") from None
    if not minimo <= valor <= maximo:
        raise ConfiguracionInvalida(f"{nombre} debe estar entre {minimo} y {maximo}")
    return valor


def _tokens(env) -> dict[str, str]:
    ruta, texto = env.get("SIMULADOR_TOKENS_FILE", ""), env.get("SIMULADOR_TOKENS_JSON", "")
    if ruta:
        try:
            with open(ruta, encoding="utf-8") as archivo:
                texto = archivo.read()
        except OSError as exc:
            raise ConfiguracionInvalida(f"No se pudo leer SIMULADOR_TOKENS_FILE: {exc.strerror}") from None
    if not texto:
        raise ConfiguracionInvalida("Definir SIMULADOR_TOKENS_FILE o SIMULADOR_TOKENS_JSON (ver simuladores/tokens.py)")
    try:
        tokens = json.loads(texto)
    except json.JSONDecodeError:
        raise ConfiguracionInvalida("Los tokens deben ser JSON {actor_id: token}") from None
    if not isinstance(tokens, dict) or not tokens or not all(
        isinstance(k, str) and k and isinstance(v, str) and v for k, v in tokens.items()
    ):
        raise ConfiguracionInvalida("Los tokens deben ser JSON {actor_id: token} no vacío")
    return tokens


def desde_entorno(env=None) -> ConfigSimulador:
    env = os.environ if env is None else env
    try:
        modulo = Modulo(env.get("SIMULADOR_MODULO", ""))
    except ValueError:
        raise ConfiguracionInvalida("SIMULADOR_MODULO debe ser usuarios, productos o prestamos") from None
    url = env.get("AUDITORIAS_URL", "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ConfiguracionInvalida("AUDITORIAS_URL es obligatoria (p. ej. el DNS del Service en Kubernetes)")
    return ConfigSimulador(
        modulo=modulo,
        auditorias_url=url,
        tokens=_tokens(env),
        timeout_conexion_s=_numero(env, "AUDITORIAS_TIMEOUT_CONEXION_S", 2.0, 0.1, 10),
        timeout_lectura_s=_numero(env, "AUDITORIAS_TIMEOUT_LECTURA_S", 5.0, 0.1, 30),
        reintentos=_numero(env, "SIMULADOR_REINTENTOS", 3, 0, 5, int),
        espera_base_s=_numero(env, "SIMULADOR_ESPERA_BASE_S", 0.25, 0, 5),
        espera_max_s=_numero(env, "SIMULADOR_ESPERA_MAX_S", 2.0, 0, 10),
        semilla=_numero(env, "SIMULADOR_SEMILLA", 1, 0, 2**31, int),
    )

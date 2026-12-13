"""Verificación local de tokens JWT para Auditorías (responsable: Kevin).

Auditorías NO llama a Usuarios para validar: verifica localmente la firma con una
clave configurada (pública para RS256 o secreto compartido para HS256).
Así se mantiene sin dependencias HTTP obligatorias.

Configuración (variables de entorno; ver docs/integracion.md):

    AUDITS_JWT_ALGORITHM      RS256 | HS256  (exactamente uno; no se acepta otro)
    AUDITS_JWT_ISSUER         valor exacto esperado en ``iss``
    AUDITS_JWT_AUDIENCE       valor exacto esperado en ``aud``
    AUDITS_JWT_PUBLIC_KEY     PEM de la clave pública (RS256), o bien
    AUDITS_JWT_PUBLIC_KEY_FILE  ruta a ese PEM
    AUDITS_JWT_SECRET         secreto compartido (solo HS256, >= 32 bytes; viene de un Secret)
    AUDITS_JWT_LEEWAY_S       tolerancia de reloj, 0..120 s (por defecto 30)
    AUDITS_JWT_MAX_TTL_S      vida máxima exp-iat aceptada, 60..86400 s (por defecto 86400)

Sin configuración, o con configuración incompleta, la API FALLA CERRADA (503 para
quien presenta un token). No existe bypass, token de ejemplo ni modo inseguro.

Claims exigidos: iss, aud, sub, exp, iat. Claims de autorización:
    permisos  lista de cadenas; solo se reconocen AUDITORIAS:{GET,POST,PUT,DELETE}
    modulos   lista de módulos de origen que esa identidad puede registrar en POST
El actor es SIEMPRE ``sub``: no se acepta delegación declarada en el body ni en headers.
"""

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone

import jwt
from fastapi import HTTPException

from app.models import Modulo

logger = logging.getLogger("app")

ALGORITMOS_PERMITIDOS = frozenset({"RS256", "HS256"})
PERMISOS_CONOCIDOS = frozenset({"AUDITORIAS:GET", "AUDITORIAS:POST", "AUDITORIAS:PUT", "AUDITORIAS:DELETE"})
TAMANO_MAXIMO_TOKEN = 8192
_ENCABEZADO_401 = {"WWW-Authenticate": 'Bearer error="invalid_token"'}


class ConfiguracionInvalida(ValueError):
    pass


@dataclass(frozen=True)
class ConfiguracionJWT:
    algoritmo: str
    clave: str
    emisor: str
    audiencia: str
    margen_s: int = 30
    vida_maxima_s: int = 86400


def _entero(env, nombre, defecto, minimo, maximo):
    texto = env.get(nombre)
    if texto in (None, ""):
        return defecto
    try:
        valor = int(texto)
    except ValueError:
        raise ConfiguracionInvalida(f"{nombre} debe ser entero") from None
    if not minimo <= valor <= maximo:
        raise ConfiguracionInvalida(f"{nombre} debe estar entre {minimo} y {maximo}")
    return valor


def cargar_configuracion(env=None) -> ConfiguracionJWT | None:
    """Devuelve None si no hay ninguna variable AUDITS_JWT_*; error si está incompleta."""
    env = os.environ if env is None else env
    if not any(clave.startswith("AUDITS_JWT_") and env[clave] for clave in env):
        return None
    algoritmo = env.get("AUDITS_JWT_ALGORITHM", "").strip()
    if algoritmo not in ALGORITMOS_PERMITIDOS:
        raise ConfiguracionInvalida(f"AUDITS_JWT_ALGORITHM debe ser uno de {sorted(ALGORITMOS_PERMITIDOS)}")
    emisor = env.get("AUDITS_JWT_ISSUER", "").strip()
    audiencia = env.get("AUDITS_JWT_AUDIENCE", "").strip()
    if not emisor or not audiencia:
        raise ConfiguracionInvalida("AUDITS_JWT_ISSUER y AUDITS_JWT_AUDIENCE son obligatorios")
    if algoritmo == "HS256":
        clave = env.get("AUDITS_JWT_SECRET", "")
        if len(clave.encode()) < 32:
            raise ConfiguracionInvalida("HS256 exige AUDITS_JWT_SECRET de al menos 32 bytes")
    else:
        clave = env.get("AUDITS_JWT_PUBLIC_KEY", "").strip()
        ruta = env.get("AUDITS_JWT_PUBLIC_KEY_FILE", "").strip()
        if not clave and ruta:
            try:
                with open(ruta, encoding="ascii") as archivo:
                    clave = archivo.read().strip()
            except OSError as exc:
                raise ConfiguracionInvalida(f"No se pudo leer AUDITS_JWT_PUBLIC_KEY_FILE: {exc.strerror}") from None
        if "PRIVATE KEY" in clave:
            raise ConfiguracionInvalida("Auditorías solo debe recibir la clave PÚBLICA")
        if "PUBLIC KEY" not in clave:
            raise ConfiguracionInvalida(f"{algoritmo} exige AUDITS_JWT_PUBLIC_KEY o AUDITS_JWT_PUBLIC_KEY_FILE en PEM")
    configuracion = ConfiguracionJWT(
        algoritmo=algoritmo, clave=clave, emisor=emisor, audiencia=audiencia,
        margen_s=_entero(env, "AUDITS_JWT_LEEWAY_S", 30, 0, 120),
        vida_maxima_s=_entero(env, "AUDITS_JWT_MAX_TTL_S", 86400, 60, 86400),
    )
    # Detecta claves PEM corruptas al arrancar y no en la primera petición.
    try:
        jwt.get_algorithm_by_name(algoritmo).prepare_key(clave)
    except (ValueError, TypeError, NotImplementedError, jwt.InvalidKeyError) as exc:
        raise ConfiguracionInvalida(f"Clave no válida para {algoritmo}: {type(exc).__name__}") from None
    return configuracion


class VerificadorJWT:
    def __init__(self, configuracion: ConfiguracionJWT):
        self.configuracion = configuracion

    def verificar(self, token: str):
        from app.dependencies import Principal  # evita import circular

        c = self.configuracion
        if not token or len(token) > TAMANO_MAXIMO_TOKEN:
            raise _rechazo("token_ausente_o_demasiado_grande")
        try:
            claims = jwt.decode(
                token, c.clave, algorithms=[c.algoritmo], audience=c.audiencia, issuer=c.emisor,
                leeway=c.margen_s,
                options={"require": ["exp", "iat", "iss", "aud", "sub"], "verify_signature": True},
            )
        except jwt.ExpiredSignatureError:
            raise _rechazo("token_expirado") from None
        except jwt.InvalidAudienceError:
            raise _rechazo("audiencia_incorrecta") from None
        except jwt.InvalidIssuerError:
            raise _rechazo("emisor_incorrecto") from None
        except jwt.InvalidSignatureError:
            raise _rechazo("firma_invalida") from None
        except jwt.InvalidAlgorithmError:
            raise _rechazo("algoritmo_no_permitido") from None
        except jwt.MissingRequiredClaimError as exc:
            raise _rechazo(f"claim_faltante:{exc.claim}") from None
        except jwt.InvalidTokenError as exc:
            raise _rechazo(type(exc).__name__) from None

        ahora = datetime.now(timezone.utc).timestamp()
        emitido, expira = claims["iat"], claims["exp"]
        if not isinstance(emitido, int | float) or emitido > ahora + c.margen_s:
            raise _rechazo("iat_en_el_futuro")
        if expira - emitido > c.vida_maxima_s:
            raise _rechazo("vida_del_token_excesiva")

        actor = claims["sub"]
        if not isinstance(actor, str) or not actor.strip() or len(actor) > 200 or actor != actor.strip():
            raise _rechazo("sub_invalido")
        permisos = claims.get("permisos", [])
        modulos = claims.get("modulos", [])
        if not _lista_de_textos(permisos) or not _lista_de_textos(modulos):
            raise _rechazo("permisos_o_modulos_mal_formados")
        validos = {m.value for m in Modulo}
        return Principal(
            actor_id=actor,
            permisos=frozenset(p for p in permisos if p in PERMISOS_CONOCIDOS),
            modulos=frozenset(Modulo(m) for m in modulos if m in validos),
        )


def _lista_de_textos(valor) -> bool:
    return isinstance(valor, list) and len(valor) <= 50 and all(isinstance(v, str) for v in valor)


def _rechazo(motivo: str) -> HTTPException:
    # El motivo va al log (acotado, sin el token); al cliente un mensaje genérico.
    logger.warning("Token rechazado", extra={"motivo": motivo, "status_code": 401})
    return HTTPException(401, "Token inválido, expirado o no emitido para Auditorías", headers=_ENCABEZADO_401)


# --------------------------------------------------------------------- estado
_NO_CARGADO = object()
_verificador = _NO_CARGADO
_error_configuracion: str | None = None


def configurar(verificador: "VerificadorJWT | None", error: str | None = None) -> None:
    """Fija el verificador del proceso (lo usan el arranque y las pruebas)."""
    global _verificador, _error_configuracion
    _verificador, _error_configuracion = verificador, error


def reiniciar() -> None:
    configurar(_NO_CARGADO)  # la próxima petición vuelve a leer el entorno


def inicializar_desde_entorno() -> None:
    try:
        configuracion = cargar_configuracion()
    except ConfiguracionInvalida as exc:
        logger.error("Configuración de autenticación inválida: la API rechazará las peticiones protegidas",
                     extra={"causa": str(exc)})
        configurar(None, str(exc))
        return
    if configuracion is None:
        logger.error("Autenticación no configurada (AUDITS_JWT_*): la API rechazará las peticiones protegidas")
        configurar(None, "sin_configuracion")
        return
    logger.info("Verificación JWT local configurada", extra={
        "algoritmo": configuracion.algoritmo, "emisor": configuracion.emisor,
        "audiencia": configuracion.audiencia,
    })
    configurar(VerificadorJWT(configuracion))


def autenticar(token: str):
    if _verificador is _NO_CARGADO:
        inicializar_desde_entorno()
    if _verificador is None:
        raise HTTPException(503, "La autenticación de Auditorías no está configurada")
    return _verificador.verificar(token)

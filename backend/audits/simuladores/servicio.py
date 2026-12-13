"""Servicio HTTP de un emisor simulado (uno por pod: usuarios, productos o prestamos).

Ejecución:  uvicorn simuladores.servicio:crear_app_desde_entorno --factory --port 8080

Rutas (todas marcan ``simulacion: true``):
    GET  /health                               proceso vivo (no comprueba Auditorías)
    GET  /simulacion/estado                    estado ficticio y eventos pendientes
    POST /simulacion/operaciones               aplica una operación y emite el evento
    POST /simulacion/demo                      N operaciones variadas y deterministas
    GET  /simulacion/pendientes                eventos aceptados por el negocio y NO entregados
    POST /simulacion/pendientes/reintentar     reentrega pendientes con su MISMO cuerpo
    POST /simulacion/escenarios/reintento-identico   201 y luego 200 con el mismo registro
    POST /simulacion/escenarios/conflicto            mismo id_evento con otros datos -> 409

Si Auditorías no responde: error JSON controlado (503 conexión, 504 timeout, 502
respuesta 5xx o rechazo) con destino y causa, y log ERROR. El cambio de negocio ya
estaba confirmado: queda ``auditoria.pendiente`` en memoria (NO durable).
"""

import logging
import os
from contextlib import asynccontextmanager
from copy import deepcopy
from typing import Annotated, Any

from fastapi import Body, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.correlacion import CorrelacionMiddleware, instalar_en_logs, obtener_request_id
from app.models import ACCIONES_POR_MODULO, Accion
from simuladores.cliente_auditorias import ClienteAuditorias, ResultadoEntrega
from simuladores.configuracion import ConfigSimulador, desde_entorno
from simuladores.dominio import ErrorNegocio, crear_negocio

logger = logging.getLogger("simulador")
_ESTADO_POR_FALLA = {"conexion": 503, "timeout": 504, "http_5xx": 502, "rechazo": 502}


class Operacion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accion: Accion
    actor_id: str = Field(min_length=1, max_length=200)
    recurso_id: str | None = Field(default=None, min_length=1, max_length=200)
    datos: dict[str, Any] = Field(default_factory=dict)


class Demo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cantidad: int = Field(default=6, ge=1, le=50)


class Escenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor_id: str | None = None


class Simulador:
    def __init__(self, config: ConfigSimulador, cliente: ClienteAuditorias, generar_id=None):
        self.config = config
        self.cliente = cliente
        self.negocio = crear_negocio(config.modulo, config.semilla, generar_id)
        self.pendientes: dict[str, dict] = {}   # id_evento -> {evento, actor_id}; memoria, NO durable

    def token(self, actor_id: str) -> str:
        token = self.config.tokens.get(actor_id)
        if token is None:
            # El simulador no puede atribuirse un actor sin credencial: no hay suplantación.
            raise ErrorNegocio(422, f"El actor {actor_id!r} no tiene credencial de prueba en {self.config.servicio}")
        return token

    def actores(self) -> list[str]:
        return sorted(self.config.tokens)

    async def emitir(self, evento: dict, actor_id: str) -> ResultadoEntrega:
        resultado = await self.cliente.entregar(evento, self.token(actor_id))
        if resultado.entregado:
            self.pendientes.pop(evento["id_evento"], None)
        elif resultado.reintentable:
            self.pendientes[evento["id_evento"]] = {"evento": evento, "actor_id": actor_id}
        return resultado

    def respuesta(self, resultado: ResultadoEntrega, negocio: dict, evento: dict) -> JSONResponse:
        auditoria = {
            "entregada": resultado.entregado, "pendiente": evento["id_evento"] in self.pendientes,
            "id_evento": evento["id_evento"], "intentos": resultado.intentos,
            "estado_http": resultado.estado_http, "esperas_s": resultado.esperas_s,
        }
        cuerpo = {"simulacion": True, "servicio": self.config.servicio, "request_id": obtener_request_id(),
                  "negocio": negocio, "auditoria": auditoria}
        if resultado.entregado:
            auditoria["auditoria_id"] = (resultado.respuesta or {}).get("id")
            auditoria["nuevo"] = resultado.nuevo
            return JSONResponse(cuerpo, status_code=201)
        cuerpo.update({
            "error": "auditorias_rechazo_evento" if resultado.error == "rechazo" else "auditorias_no_disponible",
            "detail": "El cambio de negocio simulado se aplicó, pero el evento NO se entregó a Auditorías",
            "destino": resultado.destino, "causa": resultado.causa, "tipo_falla": resultado.error,
        })
        if resultado.error == "rechazo":
            cuerpo["detalle_auditorias"] = resultado.respuesta
        return JSONResponse(cuerpo, status_code=_ESTADO_POR_FALLA[resultado.error])

    async def operar(self, op: Operacion) -> JSONResponse:
        self.token(op.actor_id)   # antes de tocar el negocio
        evento, negocio = self.negocio.operar(op.accion, op.actor_id, op.recurso_id, op.datos)
        logger.info("Operación de negocio SIMULADA confirmada; se emite el evento", extra={
            "modulo": evento["modulo"], "accion": evento["accion"], "id_evento": evento["id_evento"],
        })
        return self.respuesta(await self.emitir(evento, op.actor_id), negocio, evento)


def _error_negocio(exc: ErrorNegocio) -> JSONResponse:
    return JSONResponse({"simulacion": True, "detail": exc.detalle, "request_id": obtener_request_id()},
                        status_code=exc.estado)


def crear_app(config: ConfigSimulador, transport=None, dormir=None, generar_id=None) -> FastAPI:
    instalar_en_logs()
    argumentos = {"transport": transport} if transport is not None else {}
    if dormir is not None:
        argumentos["dormir"] = dormir

    @asynccontextmanager
    async def ciclo(app: FastAPI):
        logger.info("Simulador iniciado (HERRAMIENTA DE PRUEBA, no es el servicio real)", extra={
            "modulo": config.modulo.value, "destino": f"{config.auditorias_url}/auditorias",
            "reintentos": config.reintentos, "timeout_lectura_s": config.timeout_lectura_s,
            "actores": len(config.tokens),
        })
        yield
        await app.state.simulador.cliente.cerrar()

    app = FastAPI(title=f"Simulador {config.modulo.value} -> Auditorías", version="1.0.0", lifespan=ciclo,
                  description="Emisor SIMULADO para pruebas de integración de Auditorías.")
    app.state.simulador = sim = Simulador(config, ClienteAuditorias(config, **argumentos), generar_id)
    app.add_exception_handler(ErrorNegocio, lambda request, exc: _error_negocio(exc))
    app.add_middleware(CorrelacionMiddleware)

    @app.get("/health")
    def health():
        return {"status": "ok", "simulacion": True, "servicio": config.servicio}

    @app.get("/simulacion/estado")
    def estado():
        return {**sim.negocio.estado(), "actores": sim.actores(), "pendientes": len(sim.pendientes),
                "acciones": sorted(a.value for a in ACCIONES_POR_MODULO[config.modulo])}

    @app.post("/simulacion/operaciones")
    async def operaciones(op: Operacion):
        return await sim.operar(op)

    @app.post("/simulacion/demo")
    async def demo(peticion: Annotated[Demo | None, Body()] = None):
        peticion = peticion or Demo()
        acciones = sorted(ACCIONES_POR_MODULO[config.modulo], key=lambda a: a.value)
        resultados = []
        for i in range(peticion.cantidad):
            accion = acciones[i % len(acciones)]
            actor = sim.actores()[i % len(sim.actores())]
            try:
                r = await sim.operar(Operacion(accion=accion, actor_id=actor))
                resultados.append({"accion": accion.value, "actor_id": actor, "estado_http": r.status_code})
            except ErrorNegocio as exc:
                resultados.append({"accion": accion.value, "actor_id": actor, "estado_http": exc.estado,
                                   "detail": exc.detalle})
        return {"simulacion": True, "request_id": obtener_request_id(), "resultados": resultados}

    @app.get("/simulacion/pendientes")
    def pendientes():
        return {"simulacion": True, "durable": False,
                "pendientes": [deepcopy(p["evento"]) for p in sim.pendientes.values()]}

    @app.post("/simulacion/pendientes/reintentar")
    async def reintentar():
        resultados = []
        for id_evento, pendiente in list(sim.pendientes.items()):
            r = await sim.emitir(pendiente["evento"], pendiente["actor_id"])
            resultados.append({"id_evento": id_evento, "entregado": r.entregado, "estado_http": r.estado_http,
                               "auditoria_id": (r.respuesta or {}).get("id") if r.entregado else None,
                               "causa": r.causa})
        return {"simulacion": True, "request_id": obtener_request_id(), "resultados": resultados,
                "pendientes_restantes": len(sim.pendientes)}

    def _actor(escenario: Escenario | None) -> str:
        return (escenario.actor_id if escenario else None) or sim.actores()[0]

    def _accion_creadora() -> Accion:
        return {"usuarios": Accion.CREAR, "productos": Accion.CREAR, "prestamos": Accion.SOLICITAR}[config.modulo.value]

    @app.post("/simulacion/escenarios/reintento-identico")
    async def reintento_identico(escenario: Annotated[Escenario | None, Body()] = None):
        actor = _actor(escenario)
        evento, _ = sim.negocio.operar(_accion_creadora(), actor)
        primero = await sim.emitir(evento, actor)
        segundo = await sim.emitir(deepcopy(evento), actor)   # mismo cuerpo: id_evento y fecha iguales
        id1, id2 = ((r.respuesta or {}).get("id") for r in (primero, segundo))
        return {"simulacion": True, "request_id": obtener_request_id(), "id_evento": evento["id_evento"],
                "primer_envio": primero.estado_http, "segundo_envio": segundo.estado_http,
                "mismo_registro": bool(id1) and id1 == id2, "auditoria_id": id1}

    @app.post("/simulacion/escenarios/conflicto")
    async def conflicto(escenario: Annotated[Escenario | None, Body()] = None):
        actor = _actor(escenario)
        evento, _ = sim.negocio.operar(_accion_creadora(), actor)
        original = await sim.emitir(evento, actor)
        alterado = {**deepcopy(evento), "detalles": {**evento["detalles"], "alterado": True}}
        segundo = await sim.emitir(alterado, actor)
        return {"simulacion": True, "request_id": obtener_request_id(), "id_evento": evento["id_evento"],
                "original": original.estado_http, "mismo_id_otros_datos": segundo.estado_http,
                "reintentado": segundo.intentos > 1}

    return app


def crear_app_desde_entorno() -> FastAPI:
    config = desde_entorno()
    os.environ.setdefault("SERVICE_NAME", config.servicio)
    from app.logging_config import setup_logging
    setup_logging()
    return crear_app(config)

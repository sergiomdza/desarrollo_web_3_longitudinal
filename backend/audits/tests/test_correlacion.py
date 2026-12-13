"""X-Request-Id: recepción, validación, generación, retorno y aislamiento concurrente."""

import asyncio
import json
import logging
import random
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from unittest.mock import Mock

from app.correlacion import CorrelacionMiddleware, es_request_id_valido, instalar_en_logs, obtener_request_id
from app.logging_config import JsonFormatter
from app.main import app
from app.models import AuditoriaEvento
from app.repository import AuditoriasRepository
from app.routers.auditorias import get_repository


@pytest.mark.parametrize("valor,valido", [
    ("req-12345678", True), (str(uuid4()), True), ("sim-usuarios:abc.def_1", True),
    ("corto", False), ("con espacio 123", False), ("x" * 129, False), ("salto\nde-linea", False),
    ("-empieza-guion", False), ("", False), (None, False), ('comilla"123456', False),
])
def test_validacion_del_encabezado(valor, valido):
    assert es_request_id_valido(valor) is valido


def test_se_conserva_genera_o_reemplaza(client):
    assert client.get("/", headers={"X-Request-Id": "req-conservado-1"}).headers["X-Request-Id"] == "req-conservado-1"
    generado = client.get("/").headers["X-Request-Id"]
    assert UUID(generado).version == 4
    reemplazado = client.get("/", headers={"X-Request-Id": "mal formado"}).headers["X-Request-Id"]
    assert reemplazado != "mal formado" and UUID(reemplazado)
    # También en errores y en rutas inexistentes.
    assert client.get("/no-existe", headers={"X-Request-Id": "req-404-abcdef"}).headers["X-Request-Id"] == "req-404-abcdef"
    assert client.get("/auditorias?limit=0", headers={"X-Request-Id": "req-422-abcdef"}).headers["X-Request-Id"] == "req-422-abcdef"


def _capturar(logger_nombre=""):
    import io
    flujo = io.StringIO()
    handler = logging.StreamHandler(flujo)
    handler.setFormatter(JsonFormatter())
    logging.getLogger(logger_nombre).addHandler(handler)
    return flujo, lambda: logging.getLogger(logger_nombre).removeHandler(handler)


def test_logs_de_negocio_y_peticion_llevan_request_id(client, evento):
    repo = Mock(spec=AuditoriasRepository)
    repo.crear.return_value = (AuditoriaEvento.model_validate(
        {**evento, "id": str(uuid4()), "registrada_en": "2026-12-12T00:00:00Z"}), True)
    app.dependency_overrides[get_repository] = lambda: repo
    flujo, quitar = _capturar()
    try:
        respuesta = client.post("/auditorias", json=evento, headers={"X-Request-Id": "sim-productos-test-0001"})
    finally:
        quitar()
        app.dependency_overrides.pop(get_repository, None)
    assert respuesta.status_code == 201
    registros = [json.loads(linea) for linea in flujo.getvalue().splitlines()]
    creada = next(r for r in registros if r["message"] == "Auditoría creada")
    atendida = next(r for r in registros if r["message"] == "Petición HTTP atendida")
    assert creada["request_id"] == atendida["request_id"] == "sim-productos-test-0001"
    assert atendida["status_code"] == 201 and atendida["ruta"] == "/auditorias"
    assert atendida["request_id_origen"] == "recibido"
    # Fuera de una petición no hay request_id.
    flujo, quitar = _capturar()
    logging.getLogger("app").info("fuera de petición")
    quitar()
    assert "request_id" not in json.loads(flujo.getvalue())


def test_health_y_metrics_no_generan_log_de_peticion(client):
    flujo, quitar = _capturar()
    try:
        client.get("/health")
        client.get("/metrics")
    finally:
        quitar()
    assert "Petición HTTP atendida" not in flujo.getvalue()


def test_concurrencia_asyncio_no_mezcla_ids():
    instalar_en_logs()
    mini = FastAPI()
    vistos = []

    @mini.get("/eco")
    async def eco():
        antes = obtener_request_id()
        await asyncio.sleep(random.random() / 50)   # intercalado real entre peticiones
        logging.getLogger("prueba").info("dentro")
        return {"antes": antes, "despues": obtener_request_id()}

    @mini.get("/eco-sync")
    def eco_sync():   # ejecutado en el pool de hilos de AnyIO
        return {"antes": obtener_request_id(), "despues": obtener_request_id()}

    mini.add_middleware(CorrelacionMiddleware, log_peticiones=False)
    handler = logging.Handler()
    handler.emit = lambda r: vistos.append((r.getMessage(), getattr(r, "request_id", None)))
    logging.getLogger("prueba").addHandler(handler)
    logging.getLogger("prueba").setLevel(logging.INFO)

    async def principal():
        transporte = httpx.ASGITransport(app=mini)
        async with httpx.AsyncClient(transport=transporte, base_url="http://prueba") as cliente:
            ids = [f"req-conc-{i:04d}-{uuid4().hex[:8]}" for i in range(80)]
            rutas = ["/eco" if i % 2 else "/eco-sync" for i in range(80)]
            respuestas = await asyncio.gather(*[
                cliente.get(ruta, headers={"X-Request-Id": rid}) for rid, ruta in zip(ids, rutas, strict=True)
            ])
            return ids, respuestas

    try:
        ids, respuestas = asyncio.run(principal())
    finally:
        logging.getLogger("prueba").removeHandler(handler)
    for rid, respuesta in zip(ids, respuestas, strict=True):
        assert respuesta.headers["X-Request-Id"] == rid
        assert respuesta.json() == {"antes": rid, "despues": rid}
    assert sorted(r for _, r in vistos) == sorted(ids[1::2])
    assert obtener_request_id() is None


def test_error_no_controlado_500_json_con_request_id():
    mini = FastAPI()

    @mini.get("/falla")
    async def falla():
        raise RuntimeError("explosión de prueba")

    mini.add_middleware(CorrelacionMiddleware)
    flujo, quitar = _capturar()

    async def principal():
        transporte = httpx.ASGITransport(app=mini, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transporte, base_url="http://prueba") as cliente:
            return await cliente.get("/falla", headers={"X-Request-Id": "req-falla-0001"})

    try:
        respuesta = asyncio.run(principal())
    finally:
        quitar()
    assert respuesta.status_code == 500
    assert respuesta.json() == {"detail": "Error interno del servidor"}
    assert respuesta.headers["X-Request-Id"] == "req-falla-0001"
    error = next(json.loads(linea) for linea in flujo.getvalue().splitlines() if "Error no controlado" in linea)
    assert error["level"] == "ERROR" and error["request_id"] == "req-falla-0001"
    assert error["error"]["type"] == "RuntimeError" and "Traceback" in error["error"]["stacktrace"]

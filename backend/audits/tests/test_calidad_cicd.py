"""Pruebas de consolidación CI/CD (Emiliano).

Complementan, sin sustituir, las pruebas de dominio de Eliam (test_api.py,
test_repository.py, test_mongo_integration.py). Son unitarias: el repositorio se
reemplaza por un Mock, así que no requieren MongoDB ni tocan ninguna base.
La matriz requisito -> prueba está en docs/calidad_cicd.md.
"""

import io
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pymongo.errors import ServerSelectionTimeoutError

from app.logging_config import JsonFormatter
from app.main import app
from app.models import ACCIONES_POR_MODULO, AuditoriaCreate, AuditoriaEvento, Modulo, PaginaAuditorias
from app.repository import AuditoriasRepository
from app.routers.auditorias import get_repository

# Una acción representativa por emisor: Usuarios, Productos/Catálogo y Préstamos.
ORIGENES = [("usuarios", "cambiar_rol"), ("productos", "modificar"), ("prestamos", "aprobar")]


@pytest.fixture
def repository():
    repo = Mock(spec=AuditoriasRepository)
    app.dependency_overrides[get_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(get_repository, None)


def registrado(datos: dict) -> AuditoriaEvento:
    """Lo que el repositorio real devuelve tras insertar (id y registrada_en propios)."""
    return AuditoriaEvento(**AuditoriaCreate(**datos).model_dump(), id=uuid4(), registrada_en=datetime.now(UTC))


@pytest.fixture
def capturar_logs():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("app")
    logger.addHandler(handler)
    yield lambda: [json.loads(linea) for linea in stream.getvalue().splitlines() if linea]
    logger.removeHandler(handler)


@pytest.mark.parametrize("modulo,accion", ORIGENES)
def test_tres_origenes_registran_evento_201(client, repository, evento, modulo, accion):
    evento.update(modulo=modulo, accion=accion, detalles={"origen": modulo, "despues": {"estado": "ok"}})
    repository.crear.return_value = (registrado(evento), True)
    response = client.post("/auditorias", json=evento)
    assert response.status_code == 201, response.text
    cuerpo = response.json()
    assert (cuerpo["modulo"], cuerpo["accion"], cuerpo["id_evento"]) == (modulo, accion, evento["id_evento"])
    assert {"id", "registrada_en"} <= cuerpo.keys()
    enviado = repository.crear.call_args.args[0]
    assert enviado.modulo == modulo and str(enviado.id_evento) == evento["id_evento"]


def test_reintento_devuelve_200_con_registro_original(client, repository, evento):
    original = registrado(evento)
    repository.crear.return_value = (original, False)
    response = client.post("/auditorias", json=evento)
    assert response.status_code == 200
    assert response.json()["id"] == str(original.id)


def test_consulta_individual_devuelve_evento(client, repository, evento):
    guardado = registrado(evento)
    repository.obtener.return_value = guardado
    response = client.get(f"/auditorias/{guardado.id}")
    assert response.status_code == 200
    assert response.json()["id"] == str(guardado.id)
    repository.obtener.assert_called_once_with(str(guardado.id))


def test_listado_paginado_respeta_limit_offset_y_total(client, repository, evento):
    items = [registrado({**evento, "id_evento": str(uuid4())}) for _ in range(2)]
    repository.listar.return_value = PaginaAuditorias(items=items, total=7, limit=2, offset=4)
    response = client.get("/auditorias?modulo=productos&limit=2&offset=4")
    assert response.status_code == 200
    pagina = response.json()
    assert (pagina["total"], pagina["limit"], pagina["offset"], len(pagina["items"])) == (7, 2, 4, 2)
    # Valores por defecto documentados cuando no se envían limit/offset.
    repository.listar.return_value = PaginaAuditorias(items=[], total=0, limit=50, offset=0)
    client.get("/auditorias")
    assert repository.listar.call_args.kwargs == {"modulo": None, "actor_id": None, "accion": None, "limit": 50, "offset": 0}


@pytest.mark.parametrize("ruta", ["/auditorias", "/auditorias/{id}"])
def test_mongo_caido_en_consultas_503_sin_filtrar_credenciales(client, repository, capturar_logs, ruta):
    # La causa simulada incluye una URI con credenciales: no debe salir ni en respuesta ni en log.
    falla = ServerSelectionTimeoutError("mongodb://usuario:secreto-prueba@mongo-service:27017 timeout")
    repository.listar.side_effect = falla
    repository.obtener.side_effect = falla
    response = client.get(ruta.format(id=uuid4()))
    assert response.status_code == 503
    assert response.json() == {"detail": "Error al comunicarse con la base de datos"}
    errores = [r for r in capturar_logs() if r["level"] == "ERROR"]
    assert errores and errores[-1]["error"]["type"] == "ServerSelectionTimeoutError"
    assert "Traceback" in errores[-1]["error"]["stacktrace"]
    assert "secreto-prueba" not in json.dumps(errores) + response.text


def test_contrato_openapi_expone_operaciones_y_respuestas():
    """Contrato generado por la app: lo que consumen emisores, simuladores y carga.

    Cuando exista contrato/openapi.yaml (Kevin), su prueba de equivalencia lo
    comparará con este documento; esta prueba no lo sustituye.
    """
    esquema = app.openapi()
    rutas = esquema["paths"]
    assert {"post", "get"} <= rutas["/auditorias"].keys()
    assert "get" in rutas["/auditorias/{id}"]
    assert {"200", "201", "401", "403", "409", "422", "503"} <= rutas["/auditorias"]["post"]["responses"].keys()
    filtros = {p["name"] for p in rutas["/auditorias"]["get"]["parameters"]}
    assert {"modulo", "actor_id", "accion", "limit", "offset"} <= filtros
    componentes = esquema["components"]["schemas"]
    entrada = componentes["AuditoriaCreate"]
    assert set(entrada["required"]) == {"id_evento", "modulo", "accion", "actor_id", "recurso_id", "fecha", "detalles"}
    assert entrada.get("additionalProperties") is False
    assert set(componentes["Modulo"]["enum"]) == {m.value for m in Modulo}
    assert set(componentes["Accion"]["enum"]) == {a.value for acciones in ACCIONES_POR_MODULO.values() for a in acciones}
    assert set(componentes["PaginaAuditorias"]["required"]) == {"items", "total", "limit", "offset"}


@pytest.mark.xfail(strict=True, reason="PENDIENTE: middleware X-Request-Id (Kevin/Juan Felipe). Al implementarlo esta prueba pasa y strict obliga a quitar el xfail.")
def test_request_id_concurrente_no_se_mezcla(client):
    ids = [f"req-{uuid4()}" for _ in range(24)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        respuestas = list(pool.map(lambda rid: client.get("/", headers={"X-Request-Id": rid}), ids))
    assert [r.headers.get("X-Request-Id") for r in respuestas] == ids

"""El contrato contrato/openapi.yaml tiene que coincidir con lo que expone el servicio.

Compara el contrato con main.app.openapi() (lo que FastAPI genera a partir del
código): rutas, métodos, parámetros, body del PATCH y los campos de Activo. Si
alguien cambia uno de esos endpoints sin actualizar el contrato (o al revés),
este test falla y avisa antes de romper a Préstamos o a Reportes.
"""

import os
import re
from pathlib import Path

import pytest
import yaml

for variable in (
    "MONGO_URI",
    "MONGO_DB_NAME",
    "CATEGORIAS_COLLECTION",
    "UBICACIONES_COLLECTION",
    "ACTIVOS_COLLECTION",
):
    os.environ.setdefault(variable, "mongodb://localhost:1" if variable == "MONGO_URI" else "test")

import main  # noqa: E402

RUTA_CONTRATO = Path(__file__).resolve().parent.parent / "contrato" / "openapi.yaml"
METODOS_HTTP = {"get", "post", "put", "patch", "delete", "head", "options"}

# Lo que consumen otros equipos; si se quita algo de aquí es un cambio MAYOR.
CONSUMIDO = {
    ("/activos", "get"),  # Reportes
    ("/activos/{activo_id}", "get"),  # Préstamos: validar el activo
    ("/activos/{activo_id}/estado", "patch"),  # Préstamos: prestar / devolver
}
CODIGOS_DOCUMENTADOS = {"200", "401", "403", "404", "409", "422", "502", "503", "504"}


@pytest.fixture(scope="module")
def contrato():
    return yaml.safe_load(RUTA_CONTRATO.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def servicio():
    return main.app.openapi()


def _resolver(documento, nodo):
    """Sigue un $ref local (#/components/...) hasta el objeto real."""
    while isinstance(nodo, dict) and "$ref" in nodo:
        partes = nodo["$ref"].lstrip("#/").split("/")
        nodo = documento
        for parte in partes:
            nodo = nodo[parte]
    return nodo


def _operaciones(documento):
    return {
        (ruta, metodo)
        for ruta, item in documento["paths"].items()
        for metodo in item
        if metodo in METODOS_HTTP
    }


def _parametros(documento, ruta, metodo, donde):
    operacion = documento["paths"][ruta][metodo]
    parametros = [_resolver(documento, p) for p in operacion.get("parameters", [])]
    return {p["name"] for p in parametros if p["in"] == donde}


def _schema_activo(documento):
    return _resolver(documento, documento["components"]["schemas"]["Activo"])


def test_el_contrato_es_openapi_3_versionado(contrato):
    assert contrato["openapi"].startswith("3.")
    assert re.fullmatch(r"\d+\.\d+\.\d+", contrato["info"]["version"])


def test_incluye_lo_que_consumen_prestamos_y_reportes(contrato):
    assert _operaciones(contrato) == CONSUMIDO


def test_cada_ruta_y_metodo_del_contrato_existe_en_el_servicio(contrato, servicio):
    faltan = _operaciones(contrato) - _operaciones(servicio)
    assert not faltan, f"El contrato documenta operaciones que el servicio no expone: {faltan}"


@pytest.mark.parametrize("ruta,metodo", sorted(CONSUMIDO))
def test_mismos_parametros_de_ruta_y_query(contrato, servicio, ruta, metodo):
    for donde in ("path", "query"):
        en_contrato = _parametros(contrato, ruta, metodo, donde)
        en_servicio = _parametros(servicio, ruta, metodo, donde)
        mensaje = f"{metodo.upper()} {ruta}: los parámetros '{donde}' no coinciden"
        assert en_contrato == en_servicio, mensaje


def test_filtros_de_reportes(contrato):
    assert _parametros(contrato, "/activos", "get", "query") == {
        "estado",
        "categoria",
        "ubicacion",
        "codigo",
        "nombre",
    }


def test_campos_de_activo_coinciden(contrato, servicio):
    del_contrato = _schema_activo(contrato)
    del_servicio = _schema_activo(servicio)
    assert set(del_contrato["properties"]) == set(del_servicio["properties"])
    # El contrato puede prometer más campos obligatorios (estado siempre viene en
    # la respuesta aunque tenga default), pero nunca menos que el servicio.
    assert set(del_servicio["required"]) <= set(del_contrato["required"])


def test_estados_coinciden(contrato, servicio):
    estados_contrato = contrato["components"]["schemas"]["EstadoActivo"]["enum"]
    estados_servicio = servicio["components"]["schemas"]["EstadoActivo"]["enum"]
    assert estados_contrato == estados_servicio


def test_body_del_patch_coincide(contrato, servicio):
    def body(documento):
        operacion = documento["paths"]["/activos/{activo_id}/estado"]["patch"]
        schema = operacion["requestBody"]["content"]["application/json"]["schema"]
        schema = _resolver(documento, schema)
        return set(schema["properties"]), set(schema["required"])

    assert body(contrato) == body(servicio)


def test_documenta_todas_las_respuestas(contrato):
    documentados = {
        codigo
        for ruta, metodo in CONSUMIDO
        for codigo in contrato["paths"][ruta][metodo]["responses"]
    }
    assert CODIGOS_DOCUMENTADOS <= documentados


def test_seguridad_cookie_o_bearer(contrato):
    esquemas = contrato["components"]["securitySchemes"]
    cookie = esquemas["cookieAuth"]
    assert (cookie["type"], cookie["in"], cookie["name"]) == ("apiKey", "cookie", "access_token")
    assert esquemas["bearerAuth"]["scheme"] == "bearer"
    assert {"cookieAuth"} in [set(s) for s in contrato["security"]]
    assert {"bearerAuth"} in [set(s) for s in contrato["security"]]


@pytest.mark.parametrize("ruta,metodo", sorted(CONSUMIDO))
def test_todas_las_operaciones_aceptan_x_request_id(contrato, ruta, metodo):
    assert "X-Request-Id" in _parametros(contrato, ruta, metodo, "header")

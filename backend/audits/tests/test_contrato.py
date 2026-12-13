"""El contrato versionado (contrato/openapi.yaml) es exactamente lo que la API expone."""

import re

from app.main import app
from app.models import ACCIONES_POR_MODULO, AuditoriaCreate, AuditoriaEvento, Modulo, PaginaAuditorias
from contrato.sincronizar import contrato_de_la_app, diferencias, leer_contrato


def test_yaml_identico_a_la_api():
    cambios = diferencias(leer_contrato(), contrato_de_la_app())
    assert not cambios, "Regenerar con: poetry run python -m contrato.sincronizar --escribir\n" + "\n".join(cambios[:20])


def test_version_semantica_igual_a_la_app():
    version = leer_contrato()["info"]["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version) and version == app.version


def test_un_solo_endpoint_de_recepcion_compartido():
    rutas = leer_contrato()["paths"]
    # Un único POST de eventos para los tres módulos; nada de rutas por módulo.
    posts = [r for r, ops in rutas.items() if "post" in ops and not r.startswith("/legacy")]
    assert posts == ["/auditorias"]
    assert not any(m.value in ruta for ruta in rutas for m in Modulo)


def test_ejemplos_validan_contra_los_modelos_y_cubren_los_tres_modulos():
    rutas = leer_contrato()["paths"]
    ejemplos = rutas["/auditorias"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    vistos = set()
    for ejemplo in ejemplos.values():
        evento = AuditoriaCreate.model_validate(ejemplo["value"])
        vistos.add((evento.modulo, evento.accion))
        # Identificadores ilustrativos, nunca presentados como eventos reales.
        assert ejemplo["value"]["id_evento"].startswith("00000000-")
    assert {m for m, _ in vistos} == set(Modulo)
    assert {a for m, a in vistos if m == Modulo.USUARIOS} == ACCIONES_POR_MODULO[Modulo.USUARIOS]
    respuestas = rutas["/auditorias"]["post"]["responses"]
    AuditoriaEvento.model_validate(respuestas["201"]["content"]["application/json"]["example"])
    PaginaAuditorias.model_validate(rutas["/auditorias"]["get"]["responses"]["200"]["content"]["application/json"]["example"])


def test_seguridad_errores_y_correlacion_documentados():
    contrato = leer_contrato()
    esquema = contrato["components"]["securitySchemes"]["BearerJWT"]
    assert esquema["scheme"] == "bearer" and esquema["bearerFormat"] == "JWT"
    for ruta, metodo in [("/auditorias", "post"), ("/auditorias", "get"), ("/auditorias/{id}", "get")]:
        operacion = contrato["paths"][ruta][metodo]
        assert operacion["security"] == [{"BearerJWT": []}]
        assert {"401", "403", "422", "503"} <= operacion["responses"].keys()
        assert any(p["name"] == "X-Request-Id" and p["in"] == "header" for p in operacion["parameters"])
        assert all("X-Request-Id" in r["headers"] for r in operacion["responses"].values())
    assert "404" in contrato["paths"]["/auditorias/{id}"]["get"]["responses"]
    assert "409" in contrato["paths"]["/auditorias"]["post"]["responses"]
    # /health no exige identidad (probes de Kubernetes).
    assert "security" not in contrato["paths"]["/health"]["get"]
    assert "audits-service" in contrato["servers"][0]["url"]


def test_diferencias_detecta_cambios():
    assert diferencias({"a": [1, {"b": 2}]}, {"a": [1, {"b": 3}]}) == ["$.a[1].b: 2 != 3"]
    assert diferencias({"a": 1}, {}) == ["$.a: solo en el YAML"]
    assert diferencias([1], [1, 2]) == ["$: 1 elementos en el YAML, 2 en la API"]

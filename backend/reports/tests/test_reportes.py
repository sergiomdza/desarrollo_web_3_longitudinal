"""CRUD de reportes y generación con datos de otros módulos."""

import httpx
import pytest
from bson import ObjectId
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from routers import reportes as router_reportes

PEDIDO = {
    "titulo": "Préstamos de octubre",
    "tipo": "prestamos",
    "periodo_inicio": "2026-10-01T00:00:00Z",
    "periodo_fin": "2026-10-31T00:00:00Z",
}


def test_crear_y_obtener(api, reporte):
    creado = api.post("/reportes", json=reporte)
    assert creado.status_code == 201
    leido = api.get(f"/reportes/{creado.json()['id']}")
    assert leido.status_code == 200
    assert leido.json()["titulo"] == reporte["titulo"]


def test_listar_filtra_por_tipo_y_ordena_del_mas_reciente(api, reporte):
    for titulo, tipo in (("Primero", "prestamos"), ("Segundo", "inventario"), ("Tercero", "prestamos")):
        api.post("/reportes", json={**reporte, "titulo": titulo, "tipo": tipo})
    titulos = [r["titulo"] for r in api.get("/reportes", params={"tipo": "prestamos"}).json()]
    assert titulos == ["Tercero", "Primero"]
    assert len(api.get("/reportes", params={"skip": 1, "limit": 1}).json()) == 1


def test_actualizar_solo_cambia_lo_enviado(api, reporte):
    id_ = api.post("/reportes", json=reporte).json()["id"]
    cambiado = api.put(f"/reportes/{id_}", json={"titulo": "Título nuevo"})
    assert cambiado.status_code == 200
    assert cambiado.json()["titulo"] == "Título nuevo"
    assert cambiado.json()["tipo"] == reporte["tipo"]
    assert api.put(f"/reportes/{id_}", json={}).json()["titulo"] == "Título nuevo"


def test_eliminar(api, reporte):
    id_ = api.post("/reportes", json=reporte).json()["id"]
    assert api.delete(f"/reportes/{id_}").status_code == 204
    assert api.get(f"/reportes/{id_}").status_code == 404


@pytest.mark.parametrize("metodo", ["get", "put", "delete"])
def test_404_si_no_existe(api, metodo):
    argumentos = {"json": {"titulo": "Da igual"}} if metodo == "put" else {}
    respuesta = getattr(api, metodo)(f"/reportes/{ObjectId()}", **argumentos)
    assert respuesta.status_code == 404
    assert respuesta.json() == {"detail": "Reporte no encontrado"}


def test_422_id_invalido(api):
    assert api.get("/reportes/no-es-un-id").status_code == 422


@pytest.mark.parametrize(
    "cambio",
    [{"titulo": "x"}, {"tipo": "otro"}, {"periodo_fin": "2026-09-01T00:00:00"}, {"metricas": {"a": "b"}}],
)
def test_422_datos_invalidos(api, reporte, cambio):
    assert api.post("/reportes", json={**reporte, **cambio}).status_code == 422


def test_generar_calcula_las_metricas_del_periodo(api, coleccion):
    respuesta = api.post("/reportes/generar", json=PEDIDO)
    assert respuesta.status_code == 201
    cuerpo = respuesta.json()
    assert cuerpo["generado_por"] == "ana@test.mx"
    # De los dos préstamos, solo uno se creó en octubre.
    assert cuerpo["metricas"]["total_prestamos"] == 1
    assert cuerpo["metricas"]["duracion_promedio_dias"] == 4
    assert coleccion.count_documents({}) == 1


@pytest.mark.parametrize(
    "tipo, usados, omitidos",
    [("inventario", ["categorias"], ["prestamos"]), ("uso_activos", ["categorias", "prestamos"], [])],
)
def test_generar_solo_llama_a_los_modulos_necesarios(api, modulos, tipo, usados, omitidos):
    assert api.post("/reportes/generar", json={**PEDIDO, "tipo": tipo}).status_code == 201
    assert all(modulos.llamadas_a(m) == 1 for m in usados)
    assert all(modulos.llamadas_a(m) == 0 for m in omitidos)


def test_generar_con_dependencia_caida_no_guarda_nada(api, modulos, coleccion):
    modulos.respuestas["prestamos"] = httpx.ConnectError("Connection refused")
    respuesta = api.post("/reportes/generar", json=PEDIDO)
    assert respuesta.status_code == 503
    assert respuesta.json()["dependencia"] == "prestamos"
    assert coleccion.count_documents({}) == 0


@pytest.mark.parametrize(
    "error, codigo",
    [(ServerSelectionTimeoutError("sin servidores"), 503), (OperationFailure("falló"), 500)],
)
def test_error_de_mongo_es_controlado(api, monkeypatch, error, codigo):
    class ColeccionCaida:
        def find_one(self, *_):
            raise error

    monkeypatch.setattr(router_reportes, "reportes", ColeccionCaida())
    respuesta = api.get(f"/reportes/{ObjectId()}")
    assert respuesta.status_code == codigo
    assert "detail" in respuesta.json()

"""Integración con Préstamos y Categorías: éxito, fallas, reintentos y degradación."""

from datetime import datetime, timezone

import httpx
import pytest

import estadisticas
from tests.conftest import ACTIVOS, PRESTAMOS

CAIDO = httpx.ConnectError("Connection refused")


def test_prestamos(api):
    cuerpo = api.get("/estadisticas/prestamos").json()
    assert cuerpo["total"] == 2
    assert cuerpo["por_estado"] == {"Lended": 1, "Requested": 1}
    assert cuerpo["duracion_promedio_dias"] == 3
    assert cuerpo["activos_mas_solicitados"][0] == {"id_activo": "1", "solicitudes": 2}


def test_activos(api):
    cuerpo = api.get("/estadisticas/activos").json()
    assert cuerpo["total"] == 2
    assert cuerpo["por_categoria"] == {"Tecnología": 2}
    assert cuerpo["valor_total"] == 150.5
    assert cuerpo["tasa_ocupacion"] == 0.5


def test_vencidos_depende_de_la_fecha_actual():
    antes = datetime(2026, 10, 4, tzinfo=timezone.utc)
    despues = datetime(2026, 10, 6, tzinfo=timezone.utc)
    assert estadisticas.de_prestamos(PRESTAMOS, antes)["vencidos"] == 0
    assert estadisticas.de_prestamos(PRESTAMOS, despues)["vencidos"] == 1


def test_sin_datos_no_divide_entre_cero():
    assert estadisticas.de_activos([])["tasa_ocupacion"] == 0
    assert estadisticas.de_prestamos([])["duracion_promedio_dias"] == 0


def test_tolera_registros_incompletos():
    """Préstamos guarda documentos viejos con otros campos: no deben tirar la estadística."""
    datos = estadisticas.de_prestamos([{"id": "viejo", "return_date": "no es fecha"}])
    assert datos["total"] == 1
    assert datos["por_estado"] == {"desconocido": 1}


@pytest.mark.parametrize(
    "falla, codigo, motivo",
    [
        (httpx.ReadTimeout("lento"), 504, "timeout"),
        (httpx.ConnectTimeout("lento"), 504, "timeout"),
        (CAIDO, 503, "sin_conexion"),
        ((500, {"detail": "boom"}), 502, "respuesta_invalida"),
        ((200, {"no": "es una lista"}), 502, "respuesta_invalida"),
    ],
)
def test_falla_de_dependencia_es_un_error_controlado(api, modulos, falla, codigo, motivo):
    modulos.respuestas["prestamos"] = falla
    respuesta = api.get("/estadisticas/prestamos", headers={"X-Request-Id": "prueba-1"})
    assert respuesta.status_code == codigo
    cuerpo = respuesta.json()
    assert cuerpo["dependencia"] == "prestamos"
    assert cuerpo["motivo"] == motivo
    assert cuerpo["request_id"] == "prueba-1"


def test_reintenta_y_se_recupera(api, modulos):
    modulos.respuestas["prestamos"] = [CAIDO, CAIDO, (200, PRESTAMOS)]
    assert api.get("/estadisticas/prestamos").status_code == 200
    assert modulos.llamadas_a("prestamos") == 3


def test_el_numero_de_reintentos_es_limitado(api, modulos):
    modulos.respuestas["prestamos"] = CAIDO
    assert api.get("/estadisticas/prestamos").status_code == 503
    assert modulos.llamadas_a("prestamos") == 3


def test_resumen_completo(api):
    cuerpo = api.get("/estadisticas/resumen").json()
    assert cuerpo["degradado"] is False
    assert cuerpo["prestamos"]["total"] == 2
    assert cuerpo["activos"]["total"] == len(ACTIVOS)


def test_resumen_degradado_si_cae_una(api, modulos):
    modulos.respuestas["categorias"] = CAIDO
    respuesta = api.get("/estadisticas/resumen")
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["degradado"] is True
    assert cuerpo["activos"] is None
    assert cuerpo["prestamos"]["total"] == 2
    assert cuerpo["dependencias_no_disponibles"] == ["categorias"]


def test_resumen_falla_si_caen_las_dos(api, modulos):
    modulos.respuestas["categorias"] = modulos.respuestas["prestamos"] = CAIDO
    assert api.get("/estadisticas/resumen").status_code == 503

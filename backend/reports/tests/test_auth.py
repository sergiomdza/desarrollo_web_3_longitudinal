"""Las rutas de escritura exigen un token emitido por Usuarios."""

import httpx
import pytest


def _rol(modulos, rol, activo=True):
    modulos.respuestas["usuarios"] = (200, {"id": "u1", "email": "a@b.mx", "rol": rol, "activo": activo})


def test_401_sin_token(anonimo, reporte, modulos):
    assert anonimo.post("/reportes", json=reporte).status_code == 401
    assert anonimo.get("/estadisticas/prestamos").status_code == 401
    assert modulos.peticiones == []


def test_las_lecturas_de_reportes_son_publicas(anonimo):
    assert anonimo.get("/reportes").status_code == 200


def test_401_token_invalido(api, reporte, modulos):
    modulos.respuestas["usuarios"] = (401, {"detail": "Could not validate credentials"})
    assert api.post("/reportes", json=reporte).status_code == 401
    assert modulos.llamadas_a("usuarios") == 1  # un token inválido no se reintenta


@pytest.mark.parametrize(
    "rol, crear, eliminar", [("Admin", 201, 404), ("Mod", 201, 403), ("Usuario", 403, 403)]
)
def test_permisos_por_rol(api, reporte, modulos, rol, crear, eliminar):
    _rol(modulos, rol)
    assert api.post("/reportes", json=reporte).status_code == crear
    assert api.delete("/reportes/65a1b2c3d4e5f6a7b8c9d0e1").status_code == eliminar


def test_403_usuario_inactivo(api, reporte, modulos):
    _rol(modulos, "Admin", activo=False)
    assert api.post("/reportes", json=reporte).status_code == 403


def test_503_si_usuarios_esta_caido(api, reporte, modulos, coleccion):
    modulos.respuestas["usuarios"] = httpx.ConnectError("Connection refused")
    respuesta = api.post("/reportes", json=reporte)
    assert respuesta.status_code == 503
    assert respuesta.json()["dependencia"] == "usuarios"
    assert coleccion.count_documents({}) == 0


def test_acepta_la_cookie_de_usuarios_y_reenvia_el_token(anonimo, modulos):
    anonimo.cookies.set("access_token", '"Bearer abc.def.ghi"')
    assert anonimo.get("/estadisticas/activos").status_code == 200
    assert modulos.peticiones[0].headers["cookie"] == 'access_token="Bearer abc.def.ghi"'

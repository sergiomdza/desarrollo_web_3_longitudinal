import pytest
from pydantic import ValidationError

from models import ESTADOS_ANTERIORES, Activo, Categoria, EstadoActivo, Ubicacion


def test_activo_validacion_basica():
    activo = Activo(
        id="66f0d0b5e0f1d3d4ab12cd34",
        codigo="ACT-001",
        nombre="Laptop Lenovo",
        categoria=Categoria(nombre="Tecnología", descripcion="Equipo de cómputo"),
        ubicacion=Ubicacion(nombre="Oficina Central", sede="Bogotá", piso=2),
        estado=EstadoActivo.LIBRE,
        valor_adquisicion=1500.0,
        descripcion="Laptop para desarrollo",
    )

    assert activo.codigo == "ACT-001"
    assert activo.estado == EstadoActivo.LIBRE


def test_activo_rechaza_valor_adquisicion_no_positivo():
    with pytest.raises(ValidationError):
        Activo(
            id="66f0d0b5e0f1d3d4ab12cd35",
            codigo="ACT-002",
            nombre="Monitor",
            categoria=Categoria(nombre="Tecnología"),
            ubicacion=Ubicacion(nombre="Sala de reuniones", sede="Bogotá", piso=1),
            estado=EstadoActivo.PRESTADO,
            valor_adquisicion=0,
        )


def test_estados_son_libre_y_prestado():
    assert [estado.value for estado in EstadoActivo] == ["libre", "prestado"]


def test_activo_nuevo_es_libre_por_defecto():
    activo = Activo(
        id="66f0d0b5e0f1d3d4ab12cd36",
        codigo="ACT-003",
        nombre="Teclado",
        categoria=Categoria(nombre="Tecnología"),
        ubicacion=Ubicacion(nombre="Almacén", sede="Bogotá"),
        valor_adquisicion=300,
    )

    assert activo.estado == EstadoActivo.LIBRE


def test_activo_rechaza_estados_anteriores():
    with pytest.raises(ValidationError):
        Activo(
            id="66f0d0b5e0f1d3d4ab12cd37",
            codigo="ACT-004",
            nombre="Mouse",
            categoria=Categoria(nombre="Tecnología"),
            ubicacion=Ubicacion(nombre="Almacén", sede="Bogotá"),
            estado="disponible",
            valor_adquisicion=150,
        )


def test_estados_anteriores_se_migran_a_libre_o_prestado():
    assert ESTADOS_ANTERIORES == {
        "disponible": EstadoActivo.LIBRE,
        "en_uso": EstadoActivo.PRESTADO,
        "mantenimiento": EstadoActivo.LIBRE,
        "baja": EstadoActivo.LIBRE,
    }

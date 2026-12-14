"""El contrato versionado debe coincidir con lo que el servicio realmente expone."""

from contrato.exportar import ARCHIVO, generar


def test_contrato_al_dia():
    assert ARCHIVO.read_text(encoding="utf-8") == generar(), (
        "contrato/openapi.yaml no coincide con la API: corre `poetry run python -m contrato.exportar`"
    )

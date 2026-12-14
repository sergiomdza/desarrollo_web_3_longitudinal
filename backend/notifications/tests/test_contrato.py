"""El contrato versionado debe coincidir con lo que la API expone."""

import json
from pathlib import Path

from scripts.exportar_contrato import contrato

ARCHIVO = Path(__file__).resolve().parents[1] / "contrato" / "openapi.yaml"


def test_contrato_versionado_coincide_con_la_api():
    texto = "\n".join(
        linea for linea in ARCHIVO.read_text(encoding="utf-8").splitlines()
        if not linea.startswith("#")
    )
    versionado = json.loads(texto)
    assert versionado == contrato(), (
        "contrato/openapi.yaml está desactualizado: "
        "corre `poetry run python scripts/exportar_contrato.py`"
    )

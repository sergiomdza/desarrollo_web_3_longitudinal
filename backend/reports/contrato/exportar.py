"""Escribe contrato/openapi.yaml a partir de la API.

Uso, desde backend/reports:  poetry run python -m contrato.exportar

tests/test_contrato.py falla si el archivo no está al día, así que el pipeline no
publica una imagen cuyo contrato no coincida con el código.
"""

import os
from pathlib import Path

import yaml

ARCHIVO = Path(__file__).with_name("openapi.yaml")


def generar() -> str:
    # Importar la app exige la configuración; para describir la API basta con que exista.
    for variable in (
        "MONGO_URI",
        "MONGO_DB",
        "MONGO_COLLECTION",
        "PRESTAMOS_URL",
        "CATEGORIAS_URL",
        "USUARIOS_URL",
    ):
        os.environ.setdefault(variable, "mongodb://sin-uso" if variable == "MONGO_URI" else "sin-uso")
    from main import app

    return yaml.safe_dump(app.openapi(), allow_unicode=True, sort_keys=False, width=100)


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"Contrato escrito en {ARCHIVO}")

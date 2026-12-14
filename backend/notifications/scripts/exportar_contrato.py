"""Regenera contrato/openapi.yaml a partir del código.

Uso (desde backend/notifications):
    poetry run python scripts/exportar_contrato.py

La prueba tests/test_contrato.py falla si el contrato versionado ya no
coincide con lo que la API expone, así que tras cambiar un endpoint hay
que correr este script y versionar el resultado.
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("USERS_SERVICE_URL", "http://users-service.proyecto-final:8000")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

DESTINO = Path(__file__).resolve().parents[1] / "contrato" / "openapi.yaml"


def contrato() -> dict:
    spec = app.openapi()
    spec["info"]["x-equipo"] = "Equipo 6 - Notificaciones"
    spec["servers"] = [
        {
            "url": "http://notificaciones.proyecto-final.svc.cluster.local",
            "description": "Service de Kubernetes (puerto 80 -> 8000)",
        }
    ]
    return spec


def main() -> None:
    # JSON es YAML válido; se escribe con indentación para que sea legible
    # y no se necesita PyYAML como dependencia.
    DESTINO.write_text(
        "# Contrato OpenAPI del módulo de Notificaciones (generado desde el código).\n"
        "# Regenerar con: poetry run python scripts/exportar_contrato.py\n"
        + json.dumps(contrato(), indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    print(f"Contrato escrito en {DESTINO}")


if __name__ == "__main__":
    main()

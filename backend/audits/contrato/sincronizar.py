"""Exporta y verifica contrato/openapi.yaml contra lo que la API expone.

Desde backend/audits:

    poetry run python -m contrato.sincronizar --escribir     # regenera el YAML desde app.openapi()
    poetry run python -m contrato.sincronizar --verificar    # falla (exit 1) si el YAML difiere del código
    poetry run python -m contrato.sincronizar --url http://localhost:8001
        # compara el YAML con /openapi.json de una instancia en ejecución (Kind con
        # port-forward, contenedor local...). Timeout explícito de 10 s.

El YAML es la versión publicada del contrato; nunca se edita a mano: los cambios se
hacen en el código (modelos/rutas de Eliam, app/contrato.py de Kevin) y se exportan.
"""

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import yaml

RUTA_CONTRATO = Path(__file__).resolve().parent / "openapi.yaml"
ENCABEZADO = (
    "# Contrato OpenAPI de Auditorías (equipo 1). GENERADO desde la aplicación con\n"
    "#   poetry run python -m contrato.sincronizar --escribir\n"
    "# No editar a mano: tests/test_contrato.py falla si difiere de app.openapi().\n"
    "# Los ejemplos son ilustrativos (UUID 00000000-...), no eventos reales.\n"
)


def contrato_de_la_app() -> dict:
    from app.main import app

    app.openapi_schema = None
    # Ida y vuelta JSON: mismos tipos que /openapi.json (sin tuplas ni enums de Python).
    return json.loads(json.dumps(app.openapi()))


def leer_contrato(ruta: Path = RUTA_CONTRATO) -> dict:
    with open(ruta, encoding="utf-8") as archivo:
        return yaml.safe_load(archivo)


class _Dumper(yaml.SafeDumper):
    pass


def _texto(dumper, valor):
    # Textos multilínea en bloque literal "|": legibles y sin perder saltos de línea.
    estilo = "|" if "\n" in valor else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", valor, style=estilo)


_Dumper.add_representer(str, _texto)


def exportar(esquema: dict) -> str:
    return ENCABEZADO + yaml.dump(esquema, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)


def diferencias(a, b, ruta="$"):
    if type(a) is not type(b):
        return [f"{ruta}: tipo {type(a).__name__} != {type(b).__name__}"]
    if isinstance(a, dict):
        salida = []
        for clave in sorted(set(a) | set(b), key=str):
            if clave not in a:
                salida.append(f"{ruta}.{clave}: solo en la API")
            elif clave not in b:
                salida.append(f"{ruta}.{clave}: solo en el YAML")
            else:
                salida.extend(diferencias(a[clave], b[clave], f"{ruta}.{clave}"))
        return salida
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{ruta}: {len(a)} elementos en el YAML, {len(b)} en la API"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in diferencias(x, y, f"{ruta}[{i}]")]
    return [] if a == b else [f"{ruta}: {a!r} != {b!r}"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--escribir", action="store_true")
    grupo.add_argument("--verificar", action="store_true")
    grupo.add_argument("--url", help="URL base de una instancia en ejecución")
    args = parser.parse_args(argv)

    if args.escribir:
        RUTA_CONTRATO.write_text(exportar(contrato_de_la_app()), encoding="utf-8", newline="\n")
        print(f"Contrato escrito en {RUTA_CONTRATO}")
        return 0
    publicado = leer_contrato()
    if args.verificar:
        expuesto, origen = contrato_de_la_app(), "app.openapi()"
    else:
        url = args.url.rstrip("/") + "/openapi.json"
        with urllib.request.urlopen(url, timeout=10) as respuesta:  # noqa: S310 - URL dada por el operador
            expuesto, origen = json.load(respuesta), url
    cambios = diferencias(publicado, expuesto)
    if cambios:
        print(f"El contrato publicado NO coincide con {origen} ({len(cambios)} diferencias):")
        for cambio in cambios[:50]:
            print("  -", cambio)
        return 1
    print(f"Contrato {publicado['info']['version']} idéntico a {origen}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

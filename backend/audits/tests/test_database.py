"""Configurar conexión no realiza cambios en una base ni necesita red."""
import importlib
import sys
from unittest.mock import patch

import pytest


def cargar(monkeypatch, cambios=None):
    for nombre, valor in {"MONGO_URI": "mongodb://mongo-pruebas:27017", "MONGO_DB": "pruebas", "MONGO_COLLECTION": "auditorias", "MONGO_TIMEOUT_MS": "5000", **(cambios or {})}.items():
        if valor is None:
            monkeypatch.delenv(nombre, raising=False)
        else:
            monkeypatch.setenv(nombre, valor)
    sys.modules.pop("app.database", None)
    return importlib.import_module("app.database")


def test_configuracion_y_limites(monkeypatch):
    with patch("pymongo.MongoClient") as client, patch("dotenv.load_dotenv"):
        modulo = cargar(monkeypatch)
        client.assert_called_once_with("mongodb://mongo-pruebas:27017", tz_aware=True, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=5000, timeoutMS=5000, w="majority")
        assert modulo.auditorias_collection is client.return_value.__getitem__.return_value.__getitem__.return_value
    sys.modules.pop("app.database", None)


@pytest.mark.parametrize("cambio", [{"MONGO_URI": None}, {"MONGO_DB": None}, {"MONGO_COLLECTION": None}, {"MONGO_TIMEOUT_MS": "0"}, {"MONGO_TIMEOUT_MS": "30001"}])
def test_configuracion_invalida_falla(monkeypatch, cambio):
    with patch("pymongo.MongoClient") as client, patch("dotenv.load_dotenv"):
        with pytest.raises(RuntimeError):
            cargar(monkeypatch, cambio)
        client.assert_not_called()
    sys.modules.pop("app.database", None)


def test_cli_configuracion_invalida_deja_error_json(monkeypatch):
    import json
    import os
    import subprocess
    import sys
    entorno = {**os.environ, "MONGO_TIMEOUT_MS": "0", "MONGO_URI": "mongodb://no-conectar", "MONGO_DB": "pruebas", "MONGO_COLLECTION": "auditorias"}
    proceso = subprocess.run([sys.executable, "-m", "app.schema"], env=entorno, capture_output=True, text=True, timeout=5)
    assert proceso.returncode == 1
    registro = json.loads(proceso.stdout.strip())
    assert registro["level"] == "ERROR"
    assert registro["error"]["type"] == "RuntimeError"

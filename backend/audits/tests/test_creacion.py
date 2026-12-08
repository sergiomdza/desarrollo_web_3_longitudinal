"""Pruebas sin MongoDB ni Usuarios reales: unittest y dependencias existentes."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO, StringIO
import json
import logging
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017")
os.environ.setdefault("MONGO_DB", "test_audits")
os.environ.setdefault("MONGO_COLLECTION", "auditorias")

from bson import BSON
from bson.codec_options import CodecOptions
from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError
from app import main
from app.auth import usuario_autenticado
from app.logging_config import JsonFormatter


def tearDownModule():
    from app.database import mongo_client
    mongo_client.close()


class Coleccion:
    def __init__(self):
        self.documentos = {}

    def insert_one(self, documento):
        if documento["_id"] in self.documentos:
            raise DuplicateKeyError("duplicado")
        # Simula tipos y precisión reales de BSON (fechas a milisegundos).
        self.documentos[documento["_id"]] = BSON.encode(documento).decode(CodecOptions(tz_aware=True))

    def find_one(self, filtro):
        return deepcopy(self.documentos.get(filtro["_id"]))


async def peticion(method, path, body=None, headers=()):
    mensajes = []
    enviado = False

    async def receive():
        nonlocal enviado
        if not enviado:
            enviado = True
            return {"type": "http.request", "body": json.dumps(body).encode() if body is not None else b"", "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        mensajes.append(message)

    path, _, query = path.partition("?")

    await main.app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": query.encode(), "root_path": "", "headers": [(b"content-type", b"application/json"), *headers],
        "client": ("127.0.0.1", 1234), "server": ("test", 80),
    }, receive, send)
    inicio = next(m for m in mensajes if m["type"] == "http.response.start")
    contenido = b"".join(m.get("body", b"") for m in mensajes if m["type"] == "http.response.body")
    return inicio["status"], contenido


class CreacionTest(unittest.TestCase):
    def setUp(self):
        self.col = Coleccion()
        self.db = patch.object(main, "auditorias_collection", self.col)
        self.db.start()
        self.addCleanup(self.db.stop)
        main.app.dependency_overrides[usuario_autenticado] = lambda: "usuario-123"
        self.addCleanup(main.app.dependency_overrides.clear)
        self.evento = {
            "id_evento": "5193d262-298c-4c76-9994-7c450b31f902",
            "modulo": "productos", "accion": "crear", "recurso_id": "producto-1",
            "fecha": "2026-12-03T10:30:00.123456-06:00",
            "detalles": {"despues": {"nombre": "Proyector", "estado": "disponible"}},
        }

    def post(self, evento=None):
        status, body = asyncio.run(peticion("POST", "/auditorias", self.evento if evento is None else evento))
        return status, json.loads(body)

    def test_crea_y_guarda_identidad_y_fecha_utc(self):
        status, body = self.post()
        self.assertEqual(status, 201)
        self.assertEqual(body["usuario"], "usuario-123")
        self.assertEqual(body["fecha"], "2026-12-03T16:30:00.123000Z")
        self.assertNotIn("_id", body)
        documento = next(iter(self.col.documentos.values()))
        self.assertIsInstance(documento["fecha"], datetime)
        self.assertEqual(documento["fecha"].utcoffset().total_seconds(), 0)

    def test_seis_eventos_permitidos(self):
        for modulo, acciones in {"productos": ["crear", "modificar", "eliminar"], "prestamos": ["solicitar", "aprobar", "devolver"]}.items():
            for accion in acciones:
                with self.subTest(modulo=modulo, accion=accion):
                    self.col.documentos.clear()
                    self.assertEqual(self.post({**self.evento, "modulo": modulo, "accion": accion})[0], 201)

    def test_reintento_retorna_mismo_registro(self):
        _, original = self.post()
        status, repetido = self.post()
        self.assertEqual(status, 200)
        self.assertEqual(repetido, original)
        self.assertEqual(len(self.col.documentos), 1)

    def test_reutilizar_evento_con_otros_datos_es_conflicto(self):
        self.post()
        self.assertEqual(self.post({**self.evento, "recurso_id": "otro"})[0], 409)
        main.app.dependency_overrides[usuario_autenticado] = lambda: "otro-usuario"
        self.assertEqual(self.post()[0], 409)
        self.assertEqual(len(self.col.documentos), 1)

    def test_validaciones(self):
        for cambio in [{"modulo": "usuarios"}, {"accion": "aprobar"}, {"recurso_id": "  "},
                       {"fecha": "2026-12-03T10:30:00"}, {"id_evento": "123"},
                       {"detalles": {}}, {"usuario": "suplantado"},
                       {"detalles": {"lista": [{"$set": "invalido"}]}}]:
            with self.subTest(cambio=cambio):
                self.assertEqual(self.post({**self.evento, **cambio})[0], 422)
        for campo in self.evento:
            with self.subTest(falta=campo):
                self.assertEqual(self.post({k: v for k, v in self.evento.items() if k != campo})[0], 422)
        self.assertFalse(self.col.documentos)

    def test_error_mongo_503_y_log_json(self):
        stream = StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(JsonFormatter())
        main.logger.addHandler(handler)
        self.addCleanup(main.logger.removeHandler, handler)
        with patch.object(self.col, "insert_one", side_effect=ServerSelectionTimeoutError("no disponible")):
            self.assertEqual(self.post()[0], 503)
        evento = json.loads(stream.getvalue())
        self.assertEqual(evento["error"]["type"], "ServerSelectionTimeoutError")
        self.assertEqual(evento["status_code"], 503)

    def test_metricas_y_log_de_creacion(self):
        with patch.object(main.logger, "info") as log:
            self.post()
            self.assertEqual(log.call_args.args[0], "Auditoría creada")
            self.assertEqual(log.call_args.kwargs["extra"]["accion"], "crear")
        self.post({**self.evento, "modulo": "invalido"})
        status, body = asyncio.run(peticion("GET", "/metrics"))
        self.assertEqual(status, 200)
        texto = body.decode()
        for nombre in ["http_requests_total", "http_request_duration_seconds_bucket",
                       "http_requests_inprogress", "http_response_size_bytes_bucket"]:
            self.assertIn(nombre, texto)
        self.assertIn('handler="/auditorias"', texto)
        self.assertIn('status="201"', texto)
        self.assertIn('status="422"', texto)

    def test_endpoint_sin_sesion_no_inserta(self):
        main.app.dependency_overrides.clear()
        with patch.object(self.col, "insert_one") as insertar:
            self.assertEqual(self.post()[0], 401)
            insertar.assert_not_called()

    def test_solo_creacion_sin_crud_heredado(self):
        for method, path in [("GET", "/auditorias"), ("GET", "/auditorias/1"),
                             ("PUT", "/auditorias/1"), ("DELETE", "/auditorias/1")]:
            self.assertIn(asyncio.run(peticion(method, path))[0], (404, 405))
        self.assertEqual(asyncio.run(peticion("GET", "/health"))[0], 200)


class AuthTest(unittest.TestCase):
    def request(self, headers=()):
        from starlette.requests import Request
        return Request({"type": "http", "headers": list(headers)})

    def test_bearer_se_adapta_a_cookie_y_usa_usuario_validado(self):
        with patch("app.auth.urlopen", return_value=BytesIO(b'{"id":"user-1","activo":true}')) as remoto:
            self.assertEqual(usuario_autenticado(self.request([(b"authorization", b"Bearer jwt.ejemplo")])), "user-1")
        self.assertEqual(remoto.call_args.args[0].get_header("Cookie"), "access_token=Bearer%20jwt.ejemplo")
        self.assertEqual(remoto.call_args.kwargs["timeout"], 5)

    def test_cookie_actual_usuarios(self):
        with patch("app.auth.urlopen", return_value=BytesIO(b'{"id":"user-1","activo":true}')):
            self.assertEqual(usuario_autenticado(self.request([(b"cookie", b'access_token="Bearer jwt.ejemplo"')])), "user-1")

    def test_falta_sesion_o_formato_invalido(self):
        for headers in [(), [(b"authorization", b"Basic abc")], [(b"authorization", b"Bearer")]]:
            with self.assertRaises(main.HTTPException) as error:
                usuario_autenticado(self.request(headers))
            self.assertEqual(error.exception.status_code, 401)

    def test_sesion_invalida_inactiva_y_caida_de_usuarios(self):
        casos = [
            (HTTPError("http://users", 401, "invalid", {}, None), 401),
            (HTTPError("http://users", 403, "forbidden", {}, None), 403),
            (HTTPError("http://users", 500, "error", {}, None), 503),
            (URLError("offline"), 503), (TimeoutError(), 503),
        ]
        for exc, esperado in casos:
            with patch("app.auth.urlopen", side_effect=exc):
                with self.assertRaises(main.HTTPException) as error:
                    usuario_autenticado(self.request([(b"authorization", b"Bearer token")]))
                self.assertEqual(error.exception.status_code, esperado)
        for payload, esperado in [(b'{"id":"user-1","activo":false}', 403), (b'{}', 503), (b'no json', 503)]:
            with patch("app.auth.urlopen", return_value=BytesIO(payload)):
                with self.assertRaises(main.HTTPException) as error:
                    usuario_autenticado(self.request([(b"authorization", b"Bearer token")]))
                self.assertEqual(error.exception.status_code, esperado)


if __name__ == "__main__":
    unittest.main()

"""Consulta de auditorías por usuario, sin MongoDB ni Usuarios reales."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

from pymongo.errors import ServerSelectionTimeoutError

from test_creacion import peticion
from app import main
from app.auth import usuario_autenticado


class Cursor:
    def __init__(self, documentos):
        self.documentos = documentos

    def sort(self, campos):
        for campo, direccion in reversed(campos):
            self.documentos.sort(key=lambda d: d[campo], reverse=direccion < 0)
        return self

    def skip(self, n):
        self.documentos = self.documentos[n:]
        return self

    def limit(self, n):
        self.documentos = self.documentos[:n]
        return self

    def __iter__(self):
        return iter(self.documentos)


class ColeccionConsulta:
    def __init__(self, documentos):
        self.documentos = documentos

    def _coinciden(self, filtro):
        return [d for d in self.documentos
                if d.get("usuario") == filtro["usuario"] and ("id_evento" in d) == filtro["id_evento"]["$exists"]]

    def count_documents(self, filtro):
        return len(self._coinciden(filtro))

    def find(self, filtro, proyeccion):
        return Cursor([{k: v for k, v in deepcopy(d).items() if proyeccion.get(k, 1)} for d in self._coinciden(filtro)])


def auditoria(n, usuario="usuario-1"):
    fecha = datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(hours=n)
    return {
        "_id": f"productos:{n}", "id": f"auditoria-{n}", "id_evento": f"00000000-0000-0000-0000-{n:012d}",
        "modulo": "productos", "accion": "crear", "recurso_id": f"producto-{n}", "fecha": fecha,
        "detalles": {"despues": {"nombre": f"Producto {n}"}}, "usuario": usuario, "registrada_en": fecha,
    }


class ConsultaPorUsuarioTest(unittest.TestCase):
    def setUp(self):
        historico = {"_id": "viejo", "id": 1, "nombre": "CRUD anterior", "usuario": "usuario-1",
                     "fecha": datetime(2025, 1, 1, tzinfo=timezone.utc)}
        self.col = ColeccionConsulta([auditoria(1), auditoria(3), auditoria(2), auditoria(4, "otro"), historico])
        self.db = patch.object(main, "auditorias_collection", self.col)
        self.db.start()
        self.addCleanup(self.db.stop)
        main.app.dependency_overrides[usuario_autenticado] = lambda: "admin-1"
        self.addCleanup(main.app.dependency_overrides.clear)

    def get(self, path):
        status, body = asyncio.run(peticion("GET", path))
        return status, json.loads(body)

    def test_devuelve_solo_auditorias_del_usuario_mas_recientes_primero(self):
        status, body = self.get("/auditorias/usuario/usuario-1")
        self.assertEqual(status, 200)
        self.assertEqual(body["usuario"], "usuario-1")
        self.assertEqual(body["total"], 3)
        self.assertEqual([a["id"] for a in body["auditorias"]], ["auditoria-3", "auditoria-2", "auditoria-1"])
        self.assertTrue(all(a["usuario"] == "usuario-1" and "_id" not in a for a in body["auditorias"]))
        self.assertEqual(body["auditorias"][0]["fecha"], "2026-12-01T03:00:00Z")

    def test_paginacion(self):
        status, body = self.get("/auditorias/usuario/usuario-1?limit=1&skip=1")
        self.assertEqual(status, 200)
        self.assertEqual((body["total"], body["limit"], body["skip"]), (3, 1, 1))
        self.assertEqual([a["id"] for a in body["auditorias"]], ["auditoria-2"])

    def test_usuario_sin_auditorias(self):
        status, body = self.get("/auditorias/usuario/sin-acciones")
        self.assertEqual(status, 200)
        self.assertEqual((body["total"], body["auditorias"]), (0, []))

    def test_parametros_invalidos(self):
        for path in ["/auditorias/usuario/  ", "/auditorias/usuario/" + "x" * 201,
                     "/auditorias/usuario/u?limit=0", "/auditorias/usuario/u?limit=101", "/auditorias/usuario/u?skip=-1"]:
            with self.subTest(path=path):
                self.assertEqual(asyncio.run(peticion("GET", path))[0], 422)

    def test_error_mongo_503(self):
        with patch.object(self.col, "count_documents", side_effect=ServerSelectionTimeoutError("no disponible")):
            self.assertEqual(asyncio.run(peticion("GET", "/auditorias/usuario/usuario-1"))[0], 503)

    def test_sin_sesion_401(self):
        main.app.dependency_overrides.clear()
        self.assertEqual(asyncio.run(peticion("GET", "/auditorias/usuario/usuario-1"))[0], 401)


if __name__ == "__main__":
    unittest.main()

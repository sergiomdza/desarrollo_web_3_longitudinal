"""Reemplaza Auditoría por un doble en todas las pruebas, salvo las marcadas auditoria_real."""

import pytest

import auditoria_client


class AuditoriaFalsa:
    def __init__(self):
        self.eventos = []
        self.falla = None

    def registrar(self, accion, activo, usuario):
        if self.falla is not None:
            raise self.falla
        self.eventos.append({"accion": accion, "activo": activo, "usuario": usuario})


@pytest.fixture(autouse=True)
def auditoria_falsa(request, monkeypatch):
    if request.node.get_closest_marker("auditoria_real"):
        yield None
        return
    falsa = AuditoriaFalsa()
    monkeypatch.setattr(auditoria_client, "registrar", falsa.registrar)
    yield falsa

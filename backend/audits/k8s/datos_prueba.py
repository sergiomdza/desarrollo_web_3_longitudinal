"""Eventos conocidos: valida el contrato de Eliam y comprueba persistencia por HTTP."""
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.models import AuditoriaCreate

BASE = "http://audits-service.proyecto-final.svc.cluster.local:8001"


def main():
    cred = json.loads(Path("/secretos/credenciales.json").read_text())
    known = Path("/tmp/audits-conocidos.json")
    if sys.argv[1] == "guardar":
        ids = []
        for module, action in [("usuarios", "crear"), ("productos", "modificar"), ("prestamos", "aprobar")]:
            actor = cred["emisores"][module][0]
            evento = AuditoriaCreate(id_evento=uuid4(), modulo=module, accion=action, actor_id=actor["actor_id"], recurso_id="prueba-persistencia", fecha=datetime.now(timezone.utc), detalles={"prueba": "Juan Ake, entorno aislado"})
            req = urllib.request.Request(BASE + "/auditorias", data=evento.model_dump_json().encode(), headers={"Content-Type": "application/json", "Authorization": "Bearer " + actor["token"]})
            with urllib.request.urlopen(req, timeout=10) as response:
                assert response.status == 201
                ids.append(json.load(response)["id"])
        known.write_text(json.dumps(ids))
    else:
        ids = json.loads(known.read_text())
        for ident in ids:
            req = urllib.request.Request(BASE + "/auditorias/" + ident, headers={"Authorization": "Bearer " + cred["lectores"][0]["token"]})
            with urllib.request.urlopen(req, timeout=10) as response:
                assert response.status == 200 and json.load(response)["id"] == ident
    print(json.dumps({"accion": sys.argv[1], "ids": ids, "total": len(ids), "ok": True}))


if __name__ == "__main__":
    main()

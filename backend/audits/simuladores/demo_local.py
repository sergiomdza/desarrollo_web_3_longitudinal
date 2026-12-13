"""Demostración local con procesos separados y HTTP real: simuladores -> Auditorías.

Levanta un MongoDB desechable (Docker), la API y los tres simuladores como
procesos independientes, corre los escenarios y provoca dos fallas:
  1. Auditorías detenido  -> el simulador responde 503 y deja el evento pendiente.
  2. MongoDB detenido      -> Auditorías responde 503 y el simulador lo reporta como 502.

Desde backend/audits:  poetry run python -m simuladores.demo_local

Las URLs localhost/127.0.0.1 de este script son configuración de PRUEBA LOCAL; en
Kind se usan los DNS de los Services (ver docs/integracion.md). Los logs JSON de
cada proceso quedan en simuladores/.ejecuciones/<fecha>/.
"""

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

from simuladores import escenarios, tokens

MODULO = Path(__file__).resolve().parent.parent
SECRETOS = MODULO / "simuladores" / ".secretos"
MONGO = "audits-demo-mongo"
PUERTO_MONGO, PUERTO_API = 27099, 18001
SIMULADORES = {"usuarios": 18101, "productos": 18102, "prestamos": 18103}


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True)


def iniciar(nombre, comando, env, carpeta):
    log = open(carpeta / f"{nombre}.log", "a", encoding="utf-8")
    return subprocess.Popen(comando, cwd=MODULO, env={**os.environ, **env}, stdout=log, stderr=subprocess.STDOUT)


def esperar(url, segundos=30):
    limite = time.time() + segundos
    while time.time() < limite:
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} no respondió en {segundos} s")


def main():
    carpeta = MODULO / "simuladores" / ".ejecuciones" / datetime.now().strftime("%Y%m%d-%H%M%S")
    carpeta.mkdir(parents=True)
    tokens.paquete(SECRETOS, 8 * 3600)   # tokens de PRUEBA nuevos para esta ejecución

    mongo_env = {"MONGO_URI": f"mongodb://127.0.0.1:{PUERTO_MONGO}", "MONGO_DB": "audits_demo",
                 "MONGO_COLLECTION": "auditorias"}
    api_env = {**mongo_env, "SERVICE_NAME": "audits-api", "MONGO_TIMEOUT_MS": "2000"}
    for linea in (SECRETOS / "api.env").read_text().splitlines():
        if linea and not linea.startswith("#"):
            clave, valor = linea.split("=", 1)
            api_env[clave] = valor
    uvicorn = [sys.executable, "-m", "uvicorn"]
    procesos = {}

    def iniciar_api():
        procesos["api"] = iniciar("audits-api", [*uvicorn, "app.main:app", "--port", str(PUERTO_API)], api_env, carpeta)
        esperar(f"http://127.0.0.1:{PUERTO_API}/health")

    docker("run", "-d", "--rm", "--name", MONGO, "-p", f"{PUERTO_MONGO}:27017", "mongo:7.0")
    try:
        time.sleep(3)
        subprocess.run([sys.executable, "-m", "app.schema"], cwd=MODULO, env={**os.environ, **mongo_env}, check=True,
                       capture_output=True)
        iniciar_api()
        for modulo, puerto in SIMULADORES.items():
            procesos[modulo] = iniciar(f"simulador-{modulo}", [
                *uvicorn, "simuladores.servicio:crear_app_desde_entorno", "--factory", "--port", str(puerto)], {
                "SIMULADOR_MODULO": modulo, "SERVICE_NAME": f"simulador-{modulo}",
                "AUDITORIAS_URL": f"http://127.0.0.1:{PUERTO_API}",
                "SIMULADOR_TOKENS_FILE": str(SECRETOS / f"tokens-{modulo}.json"),
            }, carpeta)
            esperar(f"http://127.0.0.1:{puerto}/health")

        os.environ.update({"AUDITORIAS_URL": f"http://127.0.0.1:{PUERTO_API}",
                           **{f"SIM_{m.upper()}_URL": f"http://127.0.0.1:{p}" for m, p in SIMULADORES.items()}})
        codigos = []
        print("\n### Escenario normal")
        codigos.append(escenarios.main(["normal", "--salida", str(carpeta / "normal.json")]))

        print("\n### Auditorías detenido")
        procesos["api"].terminate()
        procesos["api"].wait(10)
        codigos.append(escenarios.main(["caida", "--salida", str(carpeta / "caida.json")]))

        print("\n### Auditorías restaurado")
        iniciar_api()
        codigos.append(escenarios.main(["recuperacion", "--salida", str(carpeta / "recuperacion.json")]))

        print("\n### MongoDB detenido (falla DENTRO de Auditorías)")
        docker("pause", MONGO)
        r = httpx.post(f"http://127.0.0.1:{SIMULADORES['productos']}/simulacion/operaciones", timeout=60,
                       json={"accion": "crear", "actor_id": "catalogo-sim-1"}, headers={"X-Request-Id": "demo-mongo-caido-01"})
        cuerpo = r.json()
        ok = r.status_code == 502 and cuerpo["auditoria"]["estado_http"] == 503
        print(f"[{'OK ' if ok else 'ERR'}] simulador={r.status_code} auditorias={cuerpo['auditoria']['estado_http']} "
              f"causa={cuerpo.get('causa')}")
        codigos.append(0 if ok else 1)
        docker("unpause", MONGO)
        print(f"\nLogs y resultados en {carpeta}")
        return max(codigos)
    finally:
        for proceso in procesos.values():
            proceso.terminate()
        subprocess.run(["docker", "rm", "-f", MONGO], capture_output=True)


if __name__ == "__main__":
    sys.exit(main())

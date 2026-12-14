"""Fallas explícitas solo en Kind audits-*; conserva PVC y restaura las réplicas."""
import argparse
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    parser.add_argument("--caso", choices=["resiliencia", "mongo", "rollout", "hpa"], required=True)
    parser.add_argument("--imagen", default="")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if not args.context.startswith("kind-audits-"):
        parser.error("Fallas autorizadas solo en el clúster aislado kind-audits-*")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    kube = ["kubectl", "--context", args.context, "-n", "proyecto-final"]
    commands = []

    def run(*parts):
        commands.append({"utc": datetime.now(timezone.utc).isoformat(), "comando": [*kube, *parts]})
        return subprocess.check_output([*kube, *parts], text=True)

    before = json.loads(run("get", "deployment", "audits-api", "-o", "json"))
    old_image = before["spec"]["template"]["spec"]["containers"][0]["image"]
    (out / "antes.json").write_text(run("get", "pods", "-l", "app=audits-api", "-o", "json"))
    (out / "datos-antes.json").write_text(run("exec", "audits-generador", "--", "python", "/scripts/datos_prueba.py", "guardar"))
    duration = 150 if args.caso == "hpa" else 60
    traffic_out = (out / "trafico-resumen.json").open("w")
    traffic = subprocess.Popen([*kube, "exec", "audits-generador", "--", "python", "/scripts/trafico.py", "--seconds", str(duration), "--workers", "16"], stdout=traffic_out)
    samples = []
    try:
        time.sleep(10)
        if args.caso == "resiliencia":
            pods = json.loads(run("get", "pods", "-l", "app=audits-api", "-o", "json"))
            victim = next(p["metadata"]["name"] for p in pods["items"] if not p["metadata"].get("deletionTimestamp"))
            run("delete", "pod", victim, "--wait=false")
        elif args.caso == "mongo":
            run("scale", "statefulset/audits-mongo", "--replicas=0")
            time.sleep(25)
            run("scale", "statefulset/audits-mongo", "--replicas=1")
            run("rollout", "status", "statefulset/audits-mongo", "--timeout=180s")
        elif args.caso == "rollout":
            if not re.search(r":[0-9a-f]{40}$", args.imagen) or args.imagen == old_image:
                raise ValueError("El rollout requiere otra imagen real; no un restart")
            run("set", "image", "deployment/audits-api", "audits-api=" + args.imagen)
            run("rollout", "status", "deployment/audits-api", "--timeout=300s")
            previous = json.loads((out / "antes.json").read_text())
            current = json.loads(run("get", "pods", "-l", "app=audits-api", "-o", "json"))
            def image_ids(pods):
                return {c["imageID"] for p in pods["items"] if not p["metadata"].get("deletionTimestamp") for c in p["status"].get("containerStatuses", [])}
            if image_ids(previous) == image_ids(current):
                raise ValueError("No cambió el contenido de la imagen; no cuenta como rollout nuevo")
        elif args.caso == "hpa":
            run("apply", "-f", str(Path(__file__).with_name("hpa.yaml")))
        # Muestrear durante la carga y, en HPA, durante la reducción posterior.
        end = time.monotonic() + (600 if args.caso == "hpa" else 65)
        while time.monotonic() < end:
            sample = {"utc": datetime.now(timezone.utc).isoformat()}
            for label, parts in [("pods", ["get", "pods", "-o", "wide"]), ("top", ["top", "pods"]), ("hpa", ["get", "hpa", "-o", "json"])]:
                try:
                    sample[label] = run(*parts)
                except subprocess.CalledProcessError:
                    sample[label] = "no disponible"
            samples.append(sample)
            if args.caso == "hpa" and traffic.poll() is not None:
                observations = []
                for observed in samples:
                    try:
                        observations.extend(x["status"].get("currentReplicas", 0) for x in json.loads(observed["hpa"])["items"])
                    except (ValueError, KeyError):
                        pass
                if observations and max(observations) > 2 and observations[-1] == 2:
                    break
            time.sleep(5)
    finally:
        if args.caso == "mongo":
            run("scale", "statefulset/audits-mongo", "--replicas=1")
        traffic.wait(timeout=duration + 20)
        traffic_out.close()
        (out / "comandos.json").write_text(json.dumps(commands, indent=2))
        (out / "recursos.json").write_text(json.dumps(samples, indent=2))
        (out / "despues.json").write_text(run("get", "pods", "-l", "app=audits-api", "-o", "json"))
        data = run("exec", "audits-generador", "--", "cat", "/tmp/trafico.jsonl")
        (out / "peticiones.jsonl").write_text(data)
    (out / "datos-despues.json").write_text(run("exec", "audits-generador", "--", "python", "/scripts/datos_prueba.py", "verificar"))
    (out / "comandos.json").write_text(json.dumps(commands, indent=2))
    summary = json.loads((out / "trafico-resumen.json").read_text())
    if args.caso in {"rollout", "resiliencia"} and summary["errores"]:
        raise SystemExit("Ensayo NO cumplido: hubo errores; ver evidencia")
    if args.caso == "hpa":
        replicas = []
        for sample in samples:
            try:
                replicas += [(sample["utc"], x["status"].get("currentReplicas", 0)) for x in json.loads(sample["hpa"])["items"]]
            except (ValueError, KeyError):
                pass
        (out / "escalado.json").write_text(json.dumps(replicas, indent=2))
        if not replicas or max(n for _, n in replicas) <= 2 or replicas[-1][1] != 2:
            raise SystemExit("HPA no demostró subida y bajada: revisar muestras/capacidad")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()

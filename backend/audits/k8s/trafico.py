"""Tráfico HTTP real entre pods para continuidad/HPA; no sustituye k6 formal."""
import argparse
import concurrent.futures
import json
import os
import statistics
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--out", default="/tmp/trafico.jsonl")
    args = parser.parse_args()
    with open("/secretos/credenciales.json") as stream:
        token = json.load(stream)["lectores"][0]["token"]
    base = os.getenv("BASE_URL", "http://audits-service.proyecto-final.svc.cluster.local:8001")
    inicio = time.monotonic()

    def trabajador(_):
        filas = []
        while time.monotonic() - inicio < args.seconds:
            start = time.monotonic()
            code = 0
            try:
                request = urllib.request.Request(base + "/auditorias?limit=10", headers={"Authorization": "Bearer " + token})
                with urllib.request.urlopen(request, timeout=10) as response:
                    response.read()
                    code = response.status
            except urllib.error.HTTPError as exc:
                code = exc.code
            except (OSError, TimeoutError):
                pass
            filas.append({"utc": datetime.now(timezone.utc).isoformat(), "status": code, "ms": (time.monotonic() - start) * 1000})
        return filas

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        filas = [f for batch in pool.map(trabajador, range(args.workers)) for f in batch]
    with open(args.out, "w") as stream:
        for fila in sorted(filas, key=lambda x: x["utc"]):
            stream.write(json.dumps(fila) + "\n")
    lat = sorted(f["ms"] for f in filas)
    summary = {"inicio_utc": min(f["utc"] for f in filas), "fin_utc": max(f["utc"] for f in filas), "peticiones": len(filas), "errores": sum(f["status"] != 200 for f in filas), "status": {str(s): sum(f["status"] == s for f in filas) for s in sorted({f["status"] for f in filas})}, "p95_ms": lat[min(len(lat) - 1, int(len(lat) * .95))], "promedio_ms": statistics.mean(lat), "workers": args.workers}
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()

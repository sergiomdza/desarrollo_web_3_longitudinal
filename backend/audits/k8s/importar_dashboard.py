"""Importa el dashboard de Juan Felipe en el Grafana local del clúster indicado."""
import argparse
import base64
import json
import subprocess
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    parser.add_argument("--url", default="http://127.0.0.1:15000")
    args = parser.parse_args()
    if not args.url.startswith(("http://127.0.0.1:", "http://localhost:")):
        parser.error("Utilizar un port-forward local")
    secret = json.loads(subprocess.check_output(["kubectl", "--context", args.context, "-n", "proyecto-final", "get", "secret", "grafana-secret", "-o", "json"]))["data"]
    user, password = (base64.b64decode(secret[k]).decode() for k in ["GRAFANA_USERNAME", "GRAFANA_PASSWORD"])
    headers = {"Authorization": "Basic " + base64.b64encode((user + ":" + password).encode()).decode(), "Content-Type": "application/json"}
    root = Path(__file__).resolve().parents[3]
    dashboard = json.loads((root / "kubernetes/audits/grafana/audits-dashboard.json").read_text())
    data = json.dumps({"dashboard": dashboard, "overwrite": True}).encode()
    with urllib.request.urlopen(urllib.request.Request(args.url + "/api/dashboards/db", data=data, headers=headers), timeout=30) as response:
        result = json.load(response)
    assert result.get("status") == "success", result
    print(json.dumps(result))
    for source in json.load(urllib.request.urlopen(urllib.request.Request(args.url + "/api/datasources", headers=headers))):
        with urllib.request.urlopen(urllib.request.Request(args.url + "/api/datasources/uid/" + source["uid"] + "/health", headers=headers), timeout=30) as response:
            status = json.load(response)
        print(source["name"], status.get("status"))
        assert status.get("status") == "OK", status


if __name__ == "__main__":
    main()

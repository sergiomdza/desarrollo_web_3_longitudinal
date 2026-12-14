"""Contrato de despliegue: probes de proceso, render CI y secretos fuera de Git."""
import subprocess
from pathlib import Path

import pytest
import yaml

MOD = Path(__file__).resolve().parents[1]
SHA = "6e6720beb8f7c146a8b81e13aee12ec8006b0d09"


def documentos(nombre):
    return list(yaml.safe_load_all((MOD / "k8s" / nombre).read_text()))


def test_api_resiliente_sin_secretos_embebidos():
    docs = documentos("api.yaml")
    assert not any(x["kind"] == "Secret" for x in docs)
    deploy = next(x for x in docs if x["kind"] == "Deployment")
    assert deploy["spec"]["replicas"] >= 2
    assert deploy["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
    container = deploy["spec"]["template"]["spec"]["containers"][0]
    for probe in ("readinessProbe", "livenessProbe", "startupProbe"):
        assert container[probe]["httpGet"]["path"] == "/health"
    assert set(container["resources"]["requests"]) == {"cpu", "memory"}
    assert set(container["resources"]["limits"]) == {"cpu", "memory"}
    assert container["env"][0]["valueFrom"]["secretKeyRef"]["name"] == "audits-database-secret"


def test_mongo_persistente_y_hpa_acotado():
    mongo = next(x for x in documentos("mongo.yaml") if x["kind"] == "StatefulSet")
    assert mongo["spec"]["volumeClaimTemplates"][0]["spec"]["resources"]["requests"]["storage"] == "2Gi"
    assert "emptyDir" not in str(mongo)
    hpa = documentos("hpa.yaml")[0]["spec"]
    assert hpa["minReplicas"] == 2 and hpa["maxReplicas"] == 4


@pytest.mark.parametrize("perfil", ["deploy", "smoke"])
def test_render_misma_base_y_sha_exacto(perfil):
    import shutil
    if not shutil.which("kubectl"):
        pytest.skip("Render se verifica en host con kubectl; no forma parte de la imagen API")
    result = subprocess.run(["bash", str(MOD / "ci/render.sh"), "--sha", SHA, "--perfil", perfil], capture_output=True, text=True, check=True)
    docs = list(yaml.safe_load_all(result.stdout))
    api = next(x for x in docs if x["kind"] == "Deployment" and x["metadata"]["name"] == "audits-api")
    assert api["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":" + SHA)
    assert not any(x["kind"] == "Secret" for x in docs)


def test_deploy_rechaza_contexto_implicito():
    result = subprocess.run(["bash", str(MOD / "k8s/desplegar.sh")], capture_output=True, text=True)
    assert result.returncode == 2
    assert "contexto Kind" in result.stderr

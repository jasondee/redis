import re

import pytest

from redis_iac.control import discovery
from redis_iac.model import ROOT


def test_no_credential_material():
    for file in ROOT.rglob("*"):
        if not file.is_file() or any(p.startswith(".") for p in file.relative_to(ROOT).parts):
            continue
        assert file.suffix not in {".key", ".pem", ".kubeconfig"}
        if file.suffix not in (".yml", ".json", ".cfg", ".py", ".md", ".csv"):
            continue
        assert not re.search(
            r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|rediss?://[^\s]+@|AKIA[A-Z0-9]{16}|(?m:^\s*(?:token|password|client-key-data)\s*:\s*\S+)",
            file.read_text(),
        ), file


def test_install_scope(monkeypatch):
    monkeypatch.setattr("redis_iac.platform.platform_checks", lambda *a: None)
    site = dict(namespace="ns", cluster_uid="id", namespace_uid="nsid", context="sandbox-dc1")
    olm = dict(
        csv="test",
        subscription="sub",
        package="pkg",
        channel="channel",
        source="source",
        source_namespace="marketplace",
    )
    run = dict(
        creates=["Subscription/sub"], policy={}, queries=[{}] * 5, site=site, olm=olm, op="install"
    )
    resources = [
        [dict(metadata=dict(uid="id"))],
        [dict(metadata=dict(uid="nsid", labels={"redis-iac.io/site": "sandbox-dc1"}))],
        [dict(spec=dict(targetNamespaces=["ns"]))],
        [],
        [],
    ]

    def inspect():
        return discovery(run, [dict(api_found=True, resources=r) for r in resources])

    obj = inspect()["apply"][0]
    assert obj["spec"]["installPlanApproval"] == "Manual"
    resources[3].append(obj)
    assert not inspect()["apply"]
    resources[4].append(
        dict(
            status=dict(phase="RequiresApproval"),
            spec=dict(clusterServiceVersionNames=["test", "unexpected"], approval="Manual"),
        )
    )
    with pytest.raises(ValueError, match="InstallPlan"):
        inspect()
    resources[4].clear()
    resources[1][0]["metadata"]["uid"] = "other"
    with pytest.raises(ValueError, match="ownership"):
        inspect()

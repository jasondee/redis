"""Opt in only on the application-network runner. No public endpoints or credentials in test logs."""

import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import time

import pytest
from kubernetes import client, config

from library.redis_probe import probe
from redis_iac.control import CONTROL, checked_evidence, locked, selection
from redis_iac.model import ROOT, load, require
from redis_iac.operations import STEPS, gate
from redis_iac.render import LABEL

pytestmark = pytest.mark.skipif(
    os.getenv("REDIS_DISPOSABLE") != "approved", reason="disposable controller only"
)
SITE = "sandbox_dc1"
CTX = "sandbox-dc1"


def run(op, db="reference"):
    proc = subprocess.run(
        ["bash", "run", op, "-i", "sandbox", "--limit", SITE, "--context", CTX, "--db", db],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=1300,
    )
    if proc.returncode:
        pytest.fail("Check the sanitized controller recap for " + op, pytrace=False)
    return proc.stdout


def approval(db, action):
    inv, _, _ = selection("sandbox", SITE, db, action, CTX)
    report = checked_evidence(inv, SITE, action, db)
    require(report.get("disposable") is True, "controller has not approved integration")
    return inv, report


def test_disposable_replay_and_drift():
    inv, report = approval("reference", "deploy")
    require(report["checks"]["test_label_change"] is True, "label drift not approved")
    site = inv.sites[SITE]
    db = inv.catalog["reference"]
    require(
        db.workload == "cache" and db.writer == SITE and db.protection == "local-only",
        "disposable local cache required",
    )
    first = run("deploy")
    second = run("deploy")
    assert int(re.search(r"changed=(\d+)", first)[1]) > 0
    assert "changed=0 " in second and "tls-login-read-deny" in run("verify")
    args = ("app.redislabs.com", "v1alpha1", site.namespace, "redisenterprisedatabases", db.name)
    with config.new_client_from_config(
        config_file=str(CONTROL / SITE / "kubeconfig"), context=CTX, persist_config=False
    ) as api:
        v1 = client.CoreV1Api(api)
        objects = client.CustomObjectsApi(api)

        def mark(expected, new):
            with locked([SITE], CONTROL / "locks"):
                _, current = approval("reference", "deploy")
                require(current["checks"]["test_label_change"] is True, "test permission expired")
                ns = v1.read_namespace(site.namespace).metadata
                require(
                    v1.read_namespace("kube-system").metadata.uid == site.cluster_uid
                    and ns.uid == site.namespace_uid
                    and ns.labels[LABEL + "site"] == CTX,
                    "target binding failed",
                )
                meta = objects.get_namespaced_custom_object(*args)["metadata"]
                require(
                    meta["labels"][LABEL + "owner"] == expected
                    and meta["labels"][LABEL + "id"] == "reference",
                    "unexpected owner",
                )
                objects.patch_namespaced_custom_object(
                    *args,
                    dict(
                        metadata=dict(
                            resourceVersion=meta["resourceVersion"], labels={LABEL + "owner": new}
                        )
                    )
                )

        mark(db.owner, "test-drift")
        try:
            assert "ownership" in run("drift")
        finally:
            mark("test-drift", db.owner)
        assert "changed=0 " in run("deploy")
        assert "tls-login-read-deny" in run("verify")


@pytest.mark.skipif(os.getenv("REDIS_DISRUPTIVE") != "approved", reason="separate change window")
@pytest.mark.parametrize("op", ["certificates", "restore", "failover"])
def test_witness_external_change(op):
    """Wait for each independent team to perform its approved step. No promotion mechanism assumed."""
    inv, report = approval("sessions", "verify")
    d = inv.catalog["sessions"]
    require(report["checks"].get("disruptive_" + op) is True, "missing change approval")
    folder = CONTROL / SITE
    target = next(iter(d.links)) if op == "failover" else SITE
    site = inv.sites[target]
    path = CONTROL / target / (op + ".json")

    def receipt():
        require(path.stat().st_uid == 0 and not path.stat().st_mode & 0o022, "untrusted receipt")
        e = load(path)
        require(
            e["database"] == "sessions" and e["site"] == target and e["operation"] == op,
            "wrong change record",
        )
        return e

    host = d.name + "." + site.domain
    app = CONTROL / target / "sessions"

    def fingerprint():
        context = ssl.create_default_context(cafile=str(app / "ca.pem"))
        with socket.create_connection((host, d.port), timeout=5) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                return hashlib.sha256(tls.getpeercert(binary_form=True)).digest()

    start = time.monotonic()
    with locked(sorted(inv.sites) if op == "failover" else [SITE], CONTROL / "locks"):
        if op == "certificates":
            before = fingerprint()
        e = receipt()
        require(e["completed"] == [], "exercise already started")
        history = []
        while time.monotonic() - start < d.rto_seconds:
            e = receipt()
            outcome = gate(op, d, target, e, time.time())
            require(
                e["completed"][: len(history)] == history
                and len(e["completed"]) <= len(history) + 1,
                "missed step",
            )
            history = e["completed"]
            if outcome["next_step"] == "complete":
                break
            time.sleep(2)
        require(history == list(STEPS[op]), "exercise timed out")
        if op == "certificates":
            require(before != fingerprint(), "certificate unchanged")
        if op == "restore":
            require(
                e["restore_host"] == "restore-" + host and e["restore_host"] != host,
                "isolation required",
            )
            host = e["restore_host"]
            app = folder / "restore"
        coverage = probe(
            dict(
                host=host,
                port=d.port,
                prefix=d.prefix,
                directory=str(app),
                write=False,
                expected_ttl=e.get("expected_ttl") if op == "restore" else None,
            )
        )
        print(
            json.dumps(
                dict(operation=op, seconds=time.monotonic() - start, coverage=coverage, **outcome)
            )
        )

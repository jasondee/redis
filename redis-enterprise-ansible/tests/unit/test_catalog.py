import copy
import json
import os
import secrets
import shutil
import subprocess

import pytest

from redis_iac.compare import plan, review
from redis_iac.control import locked, selection
from redis_iac.model import ROOT, load, read_inventory
from redis_iac.render import (
    ACL,
    BIND,
    DB,
    ROLE,
    identity,
    logical,
    render,
    snapshot,
    validate_resource,
)

QA = ROOT / "inventories/qa"
FIX = ROOT / "tests/fixtures/qa"
CAT = "group_vars/redis_sites/catalog.yml"


def command(root, op="plan", target="qa_dc1", context="qa-dc1", extra=(), success=True):
    sentinel = secrets.token_hex(30)
    env = os.environ.copy()
    env.update(K8S_AUTH_API_KEY=sentinel, KUBECONFIG="/unusable")
    r = subprocess.run(
        ["bash", "run", op, "-i", "qa", "--limit", target, "--context", context, *extra],
        cwd=root,
        text=True,
        capture_output=True,
        env=env,
        timeout=60,
    )
    output = r.stdout + r.stderr
    assert sentinel not in output
    assert (r.returncode == 0) == success, output[-900:]
    return output


def test_story_through_playbooks(tmp_path):
    project = tmp_path / "clone"
    shutil.copytree(
        ROOT,
        project,
        ignore=shutil.ignore_patterns(".ansible", ".git", "__pycache__", ".pytest_cache"),
    )
    states = []
    for stage in ("before", "after", "resized"):
        shutil.copyfile(FIX / (stage + ".yml"), project / "inventories/qa" / CAT)
        docs = {}
        for t in ("qa_dc1", "qa_dc2"):
            out = command(project, target=t, context=t.replace("_", "-"), extra=("-v",))
            data = json.JSONDecoder().raw_decode(out.split('"redis_intent_run.docs": ', 1)[1])[0]
            assert data == render(read_inventory(project / "inventories/qa", "qa"), t)
            docs[t] = {identity(x): x for x in data}
        states.append(docs)
    before, after, resized = states
    assert before["qa_dc2"] == after["qa_dc2"] == resized["qa_dc2"]
    for key, doc in before["qa_dc1"].items():
        assert doc == after["qa_dc1"][key] == resized["qa_dc1"][key]
    assert after["qa_dc1"].keys() - before["qa_dc1"].keys() == {
        k + "/reference-cache" for k in (DB, ACL, ROLE, BIND)
    }
    value = resized["qa_dc1"][DB + "/reference-cache"]["spec"]
    assert value["memorySize"] == "768MB"
    value["memorySize"] = "512MB"
    assert after == resized


@pytest.mark.parametrize(
    "target,context,extra",
    [
        ("qa_dc9", "qa-dc1", ()),
        ("*", "qa-dc1", ()),
        ("qa_dc1,qa_dc2", "qa-dc1", ()),
        ("qa_dc1", "production-dc1", ()),
        ("qa_dc1", "qa-dc1", ("--tags", "all")),
        ("qa_dc1", "qa-dc1", ("-e", "redis_job=deploy")),
        ("qa_dc1", "qa-dc1", ("-i", "production")),
    ],
)
def test_bad_selections(target, context, extra):
    command(ROOT, "deploy", target, context, ("--db", "reference", "--check", *extra), False)


def test_check_mode_and_disconnected():
    out = command(ROOT, "deploy", extra=("--db", "reference", "--check", "--diff", "-vvv"))
    assert "changed=0" in out and "deferred" in out
    assert "disabled" in command(ROOT, "deploy", extra=("--db", "reference"), success=False)
    with pytest.raises(ValueError):
        selection("production", "production_dc1", "", "plan", "production-dc1")


@pytest.mark.parametrize(
    "old,new",
    [
        ("memory_mb: 512", "memry_mb: 512"),
        ("port: 12002", "port: 12001"),
        ("memory_mb: 512", "memory_mb: 2GB"),
        ("memory_mb: 512", "memory_mb: 512\n    memory_mb: 1024"),
        ("tls: true", "tls: false"),
        ("modules: []", "modules: [unknown]"),
        ("eviction: noeviction", "eviction: allkeys-lru"),
        ("replication: true", "replication: false"),
        ("protection: local-only", "protection: undecided"),
        ("writer: qa_dc1", "writer: sandbox_dc1"),
    ],
)
def test_invalid_inputs(tmp_path, old, new):
    inv = tmp_path / "qa"
    shutil.copytree(QA, inv)
    p = inv / CAT
    assert old in p.read_text()
    p.write_text(p.read_text().replace(old, new))
    with pytest.raises(ValueError):
        read_inventory(inv, "qa")


def test_removed_file_and_precedence(tmp_path):
    inv = tmp_path / "qa"
    shutil.copytree(QA, inv)
    (inv / CAT).unlink()
    with pytest.raises(ValueError):
        read_inventory(inv, "qa")
    shutil.copyfile(FIX / "after.yml", inv / CAT)
    (inv / "host_vars/qa_dc1/shadow.yml").write_text("redis_policy: {}\n")
    with pytest.raises(ValueError):
        read_inventory(inv, "qa")


@pytest.mark.parametrize("action", ["rename", "remove", "move", "port"])
def test_stable_ids(action):
    inv = read_inventory(QA, "qa")
    if action == "remove":
        inv.catalog.pop("sessions")
    else:
        setattr(
            inv.catalog["sessions"],
            {"rename": "name", "port": "port", "move": "writer"}[action],
            {"rename": "web-sesions", "port": 12222, "move": "qa_dc2"}[action],
        )
    with pytest.raises(ValueError):
        review(inv, load(ROOT / "reviewed/qa.yml"), snapshot(inv))


def test_drift_defaults_and_protection():
    inv = read_inventory(QA, "qa")
    want = render(inv, "qa_dc1")
    assert want == render(inv, "qa_dc1")
    actual = copy.deepcopy(want)
    actual[0]["spec"]["redisEnterpriseNodeResources"]["requests"].update(
        cpu="4000m", memory="16384Mi"
    )
    db = next(x for x in actual if logical(x) == "sessions" and x["kind"] == DB)
    db["spec"].update(proxyPolicy="all-master-shards", memorySize="2GB")
    assert not plan(want, actual)["changes"]
    db["spec"].update(tlsMode="disabled", replication=False)
    assert len(plan(want, actual)["blocked"]) == 2
    assert not plan(want, actual, "reference")["apply"]
    db["spec"]["bogus"] = 1
    with pytest.raises(ValueError, match="schema"):
        validate_resource(db)


def test_growth_and_shrink():
    docs = render(read_inventory(QA, "qa"), "qa_dc1")
    old = copy.deepcopy(docs)
    d = next(x for x in old if logical(x) == "reference" and x["kind"] == DB)
    d["spec"]["memorySize"] = "256MB"
    assert plan(docs, old, "reference")["blocked"]
    assert not plan(docs, old, "reference", "scale")["blocked"]
    d["spec"]["memorySize"] = "1024MB"
    assert plan(docs, old, "reference", "scale")["blocked"]


def test_locks(tmp_path):
    with locked(["qa_dc2", "qa_dc1"], tmp_path):
        for t in ("qa_dc1", "qa_dc2"):
            with pytest.raises(ValueError, match="busy"):
                with locked([t], tmp_path):
                    pytest.fail("double lock")

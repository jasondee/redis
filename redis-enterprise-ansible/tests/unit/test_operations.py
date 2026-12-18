import pytest

from monitoring.build import build, expression, ruleset
from redis_iac.model import ROOT, Link, Override, read_inventory
from redis_iac.operations import STEPS, check_placement, gate, recovery_status
from redis_iac.render import ACL, DB, render


def inventory():
    return read_inventory(ROOT / "inventories/qa", "qa")


def pair():
    inv = inventory()
    d = inv.catalog["sessions"]
    d.protection = "replica-of"
    d.rpo_seconds = 30
    d.links = {
        "qa_dc2": Link(
            source_secret="source-db",
            ca_secret="source-ca",
            client_secret="client-tls",
            sni="web-sessions.qa-dc1.invalid",
        )
    }
    d.overrides = {"qa_dc2": Override(commands=["ping", "get", "ttl"])}
    return inv.validate_policy()


def test_replica():
    inv = pair()
    docs = render(inv, "qa_dc2")
    spec = next(d["spec"] for d in docs if d["kind"] == DB)
    assert spec["replicaReadOnly"] and spec["replicaSources"][0]["replicaSourceType"] == "SECRET"
    assert "+set" not in next(d["spec"]["acl"] for d in docs if d["kind"] == ACL)
    assert inv.catalog["sessions"].at("qa_dc2").commands == ["ping", "get", "ttl"]


def evidence():
    return dict(
        completed=["freeze", "fence", "sync"],
        observed=99,
        window_end=180,
        started=90,
        approved=True,
        healthy=True,
        routing_owner="network",
        reconciliation_frozen=True,
        writers=[],
        fenced=True,
        reachable=True,
        independent_fence=False,
        link_up=True,
        synced=True,
        authenticated_tls=True,
        lag_ms=5,
        last_sync=99,
        recovery_point=89,
        **{"from": "qa_dc1", "to": "qa_dc2"}
    )


@pytest.mark.parametrize(
    "bad",
    [
        dict(link_up=False),
        dict(synced=False),
        dict(lag_ms=31000),
        dict(writers=["qa_dc1", "qa_dc2"]),
        dict(fenced=False),
        dict(reachable=False),
        dict(last_sync=1),
        dict(approved=False),
        dict(completed=["promote"]),
        dict(to="qa_dc1"),
    ],
)
def test_block_promotion(bad):
    with pytest.raises(ValueError):
        gate("failover", pair().catalog["sessions"], "qa_dc2", evidence() | bad, 100)


def test_resume_and_failback():
    d = pair().catalog["sessions"]
    e = evidence()
    assert gate("failover", d, "qa_dc2", e, 100)["next_step"] == "promote"
    e.update(completed=list(STEPS["failover"][:4]), writers=["qa_dc2"])
    assert gate("failover", d, "qa_dc2", e, 100)["next_step"] == "route"
    with pytest.raises(ValueError):
        gate("failback", d, "qa_dc2", e | dict(rebuilt_from="qa_dc2"), 100)


def test_restore_stop_points():
    e = evidence() | dict(
        completed=[], isolated=True, target_empty_at_start=True, occupied=True, routes=[]
    )
    d = inventory().catalog["sessions"]
    with pytest.raises(ValueError):
        gate("restore", d, "qa_dc1", e, 100)
    e.update(completed=list(STEPS["restore"]), canary_match=True, ttl=95, expected_ttl=96)
    assert gate("restore", d, "qa_dc1", e, 100)["elapsed_seconds"] == 10
    with pytest.raises(ValueError):
        gate("restore", d, "qa_dc1", e | dict(ttl=-1), 100)


def test_recovery_evidence():
    db = dict(
        kind=DB,
        metadata=dict(name="sessions"),
        spec=dict(shardCount=1),
        status=dict(
            shardSyncStatuses=dict(idle=1), backupInfo=dict(lastBackupTime="1970-01-01T00:01:30Z")
        ),
    )
    probes = [dict(name="sessions", replication=True, writer=True, max_age=60)]
    assert recovery_status(db, probes, "backup", 100) == "ready"
    assert "stale" in recovery_status(db, probes, "backup", 200)
    db["status"]["shardSyncStatuses"]["link_down"] = 1
    assert "replica" in recovery_status(db, probes, "verify", 100)


def test_no_capacity():
    nodes = [
        dict(
            worker=str(i),
            zone=i,
            free_mb=14000,
            disk_mb=45000,
            slots=1,
            ready=True,
            copies=[dict(mb=500, disk_mb=5000, peer_zone=(i + 1) % 3)],
        )
        for i in range(3)
    ]
    assert check_placement(nodes, inventory().policy) > 50
    nodes[2]["slots"] = 0
    with pytest.raises(ValueError):
        check_placement(nodes, inventory().policy)


def test_catalog():
    for profile, n in [("core", 13), ("extended", 24)]:
        ids = [row["id"] for row in ruleset(profile)]
        assert len(set(ids)) == n and ids.count("RE-23") == 1
        assert len(build(profile)["groups"][0]["rules"]) == 2 * n + 1
    with pytest.raises(ValueError):
        expression("import(os)", "RE-01")


def test_enrollment():
    from monitoring.enroll import cache_hit_percent, eligible

    session = inventory().catalog["sessions"]
    cache = inventory().catalog["reference"]
    assert {"RE-04", "RE-05", "RE-18", "RE-24"}.isdisjoint(eligible(session))
    assert {"RE-03", "RE-04", "RE-05", "RE-10", "RE-11"}.isdisjoint(eligible(cache))
    assert "RE-14" not in eligible(session, maintenance=True)
    assert "RE-23" in eligible(cache)
    assert cache_hit_percent(0, 0, True) is None
    assert cache_hit_percent(80, 19, True) is None
    assert cache_hit_percent(90, 10, False) is None
    assert cache_hit_percent(90, 10, True) == 90


@pytest.mark.parametrize(
    "op",
    [
        "certificates",
        "credentials",
        "directory",
        "license",
        "upgrade",
        "scale-cluster",
        "decommission",
    ],
)
def test_maintenance_evidence(op):
    d = inventory().catalog["sessions"]
    e = evidence() | dict(completed=[STEPS[op][0]], verified={}, fresh_backup=True, compatible=True)
    with pytest.raises(ValueError):
        gate(op, d, "qa_dc1", e, 100)
    e["verified"][STEPS[op][0]] = True
    assert gate(op, d, "qa_dc1", e, 100)["next_step"] == STEPS[op][1]

"""Read-only stop points for externally owned maintenance. Never perform a promotion."""

import argparse
import json
import time
from datetime import datetime

from .control import CONTROL, locked, selection
from .model import load, require
from .render import DB

DR = ("failover", "failback", "drill")
COMMON = ("freeze", "backup", "health")
STEPS = {
    "restore": ("isolate", "empty", "import", "verify-data", "verify-ttl", "record"),
    "upgrade": COMMON + ("compatibility", "manual-plan", "csv", "rec", "redb", "clients"),
    "license": COMMON + ("stage-secret", "activate", "entitlement", "clients"),
    "certificates": COMMON + ("dual-trust", "rotate", "reload", "reconnect", "retire-old"),
    "credentials": COMMON + ("stage", "refresh", "reconnect", "revoke", "negative-test"),
    "directory": COMMON
    + ("emergency-login", "ldaps", "map-groups", "allowed", "denied", "revoke", "retest-emergency"),
    "scale-cluster": COMMON + ("placement", "grow", "rebalance", "recheck"),
    "decommission": (
        "owners",
        "dependencies",
        "fence",
        "archive",
        "restore-test",
        "retention",
        "signoff",
    ),
}
for action in DR:
    STEPS[action] = (
        "freeze",
        "fence",
        "sync",
        "promote",
        "route",
        "clients",
        "record-writer",
        "rebuild",
        "resync",
        "release",
    )


def age(timestamp, now):
    dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    require(dt.tzinfo is not None, "missing UTC offset")
    seconds = now - dt.timestamp()
    require(seconds >= 0, "future observation")
    return seconds


def recovery_status(obj, probes, op, now=None):
    now = time.time() if now is None else now
    if obj.get("kind") != DB:
        return "ready"
    db = next(p for p in probes if p["name"] == obj["metadata"]["name"])
    status = obj["status"]
    try:
        sync = status.get("shardSyncStatuses", {})
        if db["replication"] and (
            sync.get("link_down", 0)
            or sync.get("in_progress", 0)
            or sync.get("idle", 0) < obj["spec"]["shardCount"]
        ):
            return "replica synchronization unknown or incomplete"
        if not db["writer"]:
            links = status.get("replicaSourceStatuses", [])
            if len(links) != 1:
                return "missing replica source"
            link = links[0]
            if (
                link.get("lastError")
                or not link.get("endpointHost")
                or not 0 <= link["lag"] <= db["rpo"] * 1000
                or age(link["lastUpdate"], now) > db["rpo"]
            ):
                return "unhealthy Replica Of link"
        if db["max_age"] and op in ("verify", "backup", "scale", "readiness"):
            backup = status["backupInfo"]
            if (
                backup.get("backupFailureReason")
                or age(backup["lastBackupTime"], now) > db["max_age"]
            ):
                return "backup stale or failed"
    except (KeyError, ValueError, TypeError, AttributeError):
        return "missing or invalid recovery evidence"
    return "ready"


def check_placement(nodes, p):
    require(
        len(nodes) == p.nodes and len({x["worker"] for x in nodes}) == p.nodes,
        "node count or colocation",
    )
    require(len({x["zone"] for x in nodes}) >= 3, "insufficient failure domains")
    require(all(x["ready"] is True for x in nodes), "node not ready")
    reserve = []
    for lost in nodes:
        others = [n for n in nodes if n is not lost]
        free = {n["worker"]: [n["free_mb"], n["disk_mb"], n["slots"]] for n in others}
        for shard in sorted(lost["copies"], key=lambda s: -s["mb"]):
            demand = [shard["mb"], shard["disk_mb"], 1]
            require(
                min(demand) > 0 and shard["peer_zone"] != lost["zone"], "invalid replica placement"
            )
            candidates = [
                n
                for n in others
                if n["zone"] != shard["peer_zone"]
                and all(a >= b for a, b in zip(free[n["worker"]], demand))
            ]
            require(candidates, "cannot demonstrate single-node rebuild")
            chosen = max(candidates, key=lambda n: free[n["worker"]][0])
            key = chosen["worker"]
            free[key] = [a - b for a, b in zip(free[key], demand)]
        reserve.append(100 * sum(v[0] for v in free.values()) / (len(others) * p.node_gib * 1024))
    require(min(reserve) >= p.reserve_pct, "post-loss memory reserve")
    return min(reserve)


def gate(action, d, target, e, now):
    steps = STEPS[action]
    done = e["completed"]
    require(list(steps[: len(done)]) == done, "out of order or unknown step")
    require(
        0 <= now - e["observed"] <= 60 and e["window_end"] > now and e["started"] <= e["observed"],
        "stale evidence or closed window",
    )
    require(e["approved"] is True and e["healthy"] is True, "approval and health required")
    if action in DR:
        require(
            d.protection == "replica-of"
            and target in d.links
            and e["from"] == d.writer
            and e["to"] == target,
            "wrong direction",
        )
        require(
            e["routing_owner"] and e["reconciliation_frozen"] is True, "routing or freeze unknown"
        )
        require(
            e["writers"]
            == ([target] if "promote" in done else ([] if "fence" in done else [d.writer])),
            "ambiguous writer",
        )
        if "fence" in done:
            require(
                e["fenced"] is True and (e["reachable"] is True or e["independent_fence"] is True),
                "unconfirmed fencing",
            )
        if "promote" not in done:
            require(
                e["link_up"] is True
                and e["synced"] is True
                and e["authenticated_tls"] is True
                and 0 <= e["lag_ms"] <= 1000 * d.rpo_seconds
                and 0 <= now - e["last_sync"] <= d.rpo_seconds,
                "missing link, sync or RPO",
            )
        if action == "failback":
            require(
                e["rebuilt_from"] == d.writer, "former writer must first sync from current writer"
            )
        if "clients" in done:
            require(e["app_ok"] is True, "application failed")
        if "record-writer" in done:
            require(
                e["recorded_writer"] == target and e["reviewed_revision"],
                "durable writer not updated",
            )
        if "resync" in done:
            require(e["replicating_from"] == target and e["synced"], "incorrect rebuild direction")
    elif action == "restore":
        require(
            d.backup
            and e["isolated"] is True
            and e["target_empty_at_start"] is True
            and e["routes"] == [],
            "occupied or exposed restore target",
        )
        if "import" not in done:
            require(e["occupied"] is False, "target is occupied")
        if "verify-data" in done:
            require(e["canary_match"] is True, "synthetic data mismatch")
        if "verify-ttl" in done:
            require(
                0 < e["ttl"] <= d.ttl_seconds and abs(e["ttl"] - e["expected_ttl"]) <= 2,
                "incorrect restored TTL",
            )
    elif action != "decommission":
        require(
            e["fresh_backup"] is True
            and e["compatible"] is True
            and e["reconciliation_frozen"] is True,
            "maintenance requirements missing",
        )
    if action not in DR and action != "restore":
        for step in done:
            require(e["verified"].get(step) is True, "independent step verification missing")
    result = dict(
        next_step=steps[len(done)] if len(done) < len(steps) else "complete",
        elapsed_seconds=now - e["started"],
    )
    if action in DR or action == "restore":
        loss = e["started"] - e["recovery_point"]
        require(0 <= loss <= d.rpo_seconds, "recovery point exceeds RPO")
        result.update(exposure_seconds=loss, rto_breached=result["elapsed_seconds"] > d.rto_seconds)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=STEPS)
    parser.add_argument("-i", choices=["qa", "sandbox"], required=True)
    parser.add_argument("--limit", required=True)
    parser.add_argument("--context", required=True)
    parser.add_argument("--db", required=True)
    a = parser.parse_args()
    inv, _, _ = selection(a.i, a.limit, a.db, "verify", a.context)
    targets = sorted(inv.sites) if a.action in DR else [a.limit]
    path = CONTROL / a.limit / (a.action + ".json")
    with locked(targets, CONTROL / "locks"):
        require(
            path.stat().st_uid == 0 and not path.stat().st_mode & 0o022,
            "controller evidence required",
        )
        e = load(path)
        require(
            e["database"] == a.db and e["site"] == a.limit and e["operation"] == a.action,
            "wrong operation",
        )
        print(json.dumps(gate(a.action, inv.catalog[a.db], a.limit, e, time.time())))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, IndexError) as exc:
        raise SystemExit(
            str(exc) if type(exc) is ValueError else "Missing or invalid maintenance evidence"
        ) from None

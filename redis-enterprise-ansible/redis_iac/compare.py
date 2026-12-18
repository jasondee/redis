"""Field comparisons for owned intent. No server response is returned to the log."""

import re
from decimal import Decimal

from kubernetes.utils.quantity import parse_quantity

from .model import require
from .render import DB, LABEL, REC, identity, logical

SENSITIVE = ("secret", "license", "uri", "password", "token", "cert", "key")
PROTECTION = {
    "defaultUser",
    "tlsMode",
    "replication",
    "persistence",
    "backup",
    "rackAware",
    "replicaSources",
    "replicaReadOnly",
    "dataInternodeEncryption",
    "acl",
    "subjects",
    "roleRef",
    "scopes",
    "evictionPolicy",
}


def normalized(path, value):
    if value is None:
        return None
    if path.endswith(".memorySize"):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(MB|GB)", str(value))
        if m:
            return Decimal(m[1]) * (1024 if m[2] == "GB" else 1)
    if path.split(".")[-1] in ("memory", "cpu", "volumeSize"):
        return parse_quantity(value)
    return value


def differences(want, have, path="spec"):
    if isinstance(want, dict) and isinstance(have, dict):
        for k, v in want.items():
            yield from differences(v, have.get(k), path + "." + k)
    elif isinstance(want, list) and isinstance(have, list) and path.endswith(".subjects"):
        if sorted(want, key=str) != sorted(have, key=str):
            yield path, have, want
    elif normalized(path, want) != normalized(path, have) or isinstance(want, bool) != isinstance(
        have, bool
    ):
        yield path, have, want


def review(inv, baseline, current):
    require(set(current) == set(baseline), "site membership changed")
    for t, state in current.items():
        require(state["site"] == baseline[t]["site"], "site identity changed " + t)
        now = {(logical(d), d["kind"]): d for d in state["objects"]}
        for old in baseline[t]["objects"]:
            id_ = logical(old)
            latest = now.get((id_, old["kind"]))
            require(latest, f"orphan or writer move: {t}/{id_}")
            require(identity(old) == identity(latest), f"suspected rename: {t}/{id_}")
            if old["kind"] == DB:
                require(
                    old["spec"].get("replicaSources") == latest["spec"].get("replicaSources"),
                    "writer or replication change needs cutover review",
                )
                require(
                    old["spec"]["databasePort"] == latest["spec"]["databasePort"],
                    "immutable database port",
                )
    for id_, d in inv.catalog.items():
        require(id_ != "cluster", "reserved ID")


def safe_value(path, val):
    if any(s in path.lower() for s in SENSITIVE) or isinstance(val, (list, dict)):
        return "(protected)"
    if isinstance(val, str) and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", val):
        return "(redacted)"
    return val


def plan(wanted, observed, scope="", operation="plan"):
    have = {identity(x): x for x in observed}
    desired = {identity(x): x for x in wanted}
    result = {"changes": [], "blocked": [], "unmanaged": [], "apply": []}
    for key, doc in have.items():
        if key not in desired:
            if doc["metadata"].get("labels", {}).get(LABEL + "managed") == "ansible":
                result["blocked"].append(key + " orphan")
            else:
                result["unmanaged"].append(key)
                if doc["kind"] == REC or (
                    doc["kind"] == DB
                    and doc.get("spec", {}).get("databasePort")
                    in [w["spec"]["databasePort"] for w in wanted if w["kind"] == DB]
                ):
                    result["blocked"].append(key + " resource collision")
    for key, doc in desired.items():
        selected = not scope or scope == logical(doc)
        old = have.get(key)
        if old is None:
            if selected:
                result["changes"].append({"create": key})
                result["apply"].append(doc)
            elif doc["kind"] == REC:
                result["blocked"].append("missing REC")
            continue
        meta = old["metadata"]
        if meta.get("deletionTimestamp") or any(
            meta.get("labels", {}).get(k) != v for k, v in doc["metadata"]["labels"].items()
        ):
            result["blocked"].append(key + " ownership or deletion")
        spec = old.get("spec", {})
        changes = list(differences(doc["spec"], spec))
        for k in (
            "backup",
            "replicaSources",
            "replicaReadOnly",
            "modulesList",
            "rolesPermissions",
            "activeActive",
        ):
            if k not in doc["spec"] and spec.get(k):
                changes.append(("spec." + k, spec[k], None))
        if not selected and doc["kind"] != REC:
            continue
        for path, actual, expected in changes:
            field = path.split(".")[1]
            risk = "protection" if field in PROTECTION else "maintenance"
            if (
                field == "memorySize"
                and actual
                and normalized(path, actual) < normalized(path, expected)
            ):
                risk = "growth"
            if not (
                (
                    risk == "growth"
                    or (field == "nodes" and isinstance(actual, int) and actual < expected)
                )
                and operation == "scale"
                and selected
            ):
                result["blocked"].append(key + " " + path + " " + risk)
            result["changes"].append(
                dict(
                    resource=key,
                    field=path,
                    observed=safe_value(path, actual),
                    desired=safe_value(path, expected),
                    risk=risk,
                )
            )
        if changes and selected:
            result["apply"].append(doc)
    return result

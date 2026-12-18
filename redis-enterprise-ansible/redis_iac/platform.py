"""Cluster-wide reads belong to platform jobs. Check lower bounds, never grant access."""

from kubernetes.utils.quantity import parse_quantity

from .model import require
from .render import LABEL, ZONE


def platform_checks(site, policy, rows):
    version, storage, nodes, quotas, accounts, scc = rows
    require(
        len(version) == len(storage) == len(accounts) == len(scc) == 1,
        "missing platform dependency",
    )
    actual = version[0]["status"]
    require(
        actual["desired"]["version"].startswith(policy["openshift"] + ".")
        and any(c["type"] == "Available" and c["status"] == "True" for c in actual["conditions"])
        and not any(
            c["type"] in ("Progressing", "Failing") and c["status"] == "True"
            for c in actual["conditions"]
        ),
        "OpenShift version or health mismatch",
    )
    require(
        storage[0].get("provisioner") and storage[0]["metadata"]["name"] == site["storage_class"],
        "missing storage class",
    )
    require(accounts[0]["metadata"]["name"] == site["service_account"], "wrong REC service account")
    require(
        not scc[0].get("allowPrivilegedContainer", True)
        and not scc[0].get("allowPrivilegeEscalation", True)
        and "ALL" in scc[0]["requiredDropCapabilities"],
        "SCC differs from v2 requirements",
    )
    workers = {}
    for node in nodes:
        labels = node["metadata"]["labels"]
        if labels.get(LABEL + "pool") != site["worker_pool"] or node["spec"].get("unschedulable"):
            continue
        if any(t["effect"] in ("NoSchedule", "NoExecute") for t in node["spec"].get("taints", [])):
            continue
        if not any(
            c["type"] == "Ready" and c["status"] == "True" for c in node["status"]["conditions"]
        ):
            continue
        alloc = node["status"]["allocatable"]
        if (
            parse_quantity(alloc["cpu"]) >= policy["cpu"]
            and parse_quantity(alloc["memory"]) >= policy["node_gib"] * 2**30
        ):
            workers[node["metadata"]["name"]] = labels.get(ZONE)
    require(
        len(workers) >= policy["nodes"]
        and None not in workers.values()
        and len(set(workers.values())) >= 3,
        "missing eligible workers or zones",
    )
    demand = {
        "requests.cpu": policy["cpu"],
        "requests.memory": policy["node_gib"] * 2**30,
        "requests.storage": policy["disk_gib"] * 2**30,
        "persistentvolumeclaims": 1,
    }
    for quota in quotas:
        for k, v in quota["status"]["hard"].items():
            if k in demand:
                require(
                    parse_quantity(v) >= demand[k] * policy["nodes"],
                    "quota ceiling below cluster floor " + k,
                )

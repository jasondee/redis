"""Controller boundary. The caller cannot pass a credential, arbitrary flags or policy path."""

import base64
import fcntl
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .compare import plan, review
from .model import ROOT, load, read_inventory, require
from .render import ACL, BIND, DB, LABEL, REC, ROLE, digest, identity, logical, snapshot

CONTROL = Path("/etc/redis-iac")
WRITES = {"deploy", "scale", "bootstrap", "install", "probe"}
READS = {"preflight", "drift", "verify", "backup", "retire", "readiness"}
OFFLINE = {"validate", "plan"}


@contextmanager
def locked(sites, root):
    with ExitStack() as stack:
        for site in sorted(set(sites)):
            handle = stack.enter_context((root / (site + ".lock")).open("a"))
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("busy target " + site) from None
        yield


def selection(env, target, scope, op, context):
    inv = read_inventory(ROOT / "inventories" / env, env)
    require(target in inv.sites, "exact inventory alias required")
    site = inv.sites[target]
    require(site.context == context, "explicit context mismatch")
    if scope:
        require(
            scope in inv.catalog and inv.catalog[scope].present(target), "unknown database for site"
        )
    if op in ("deploy", "scale", "probe", "backup", "retire", "readiness"):
        require(scope, "one stable database ID required")
    if op in ("bootstrap", "install"):
        require(not scope, "platform job cannot have a database target")
    if op == "backup":
        require(inv.catalog[scope].backup, "backup intentionally disabled")
    state = snapshot(inv)
    prior = load(ROOT / "reviewed" / (env + ".yml"))
    review(inv, prior, state)
    return inv, state[target]["objects"], prior[target]["objects"]


def check_config(path, site):
    c = load(path)
    require(
        c["current-context"] == site.context
        and len(c["contexts"]) == len(c["clusters"]) == len(c["users"]) == 1,
        "single pinned kube context required",
    )
    ctx = c["contexts"][0]
    cluster = c["clusters"][0]
    user = c["users"][0]
    require(
        ctx["name"] == site.context
        and ctx["context"]
        == dict(cluster=cluster["name"], user=user["name"], namespace=site.namespace),
        "context binding",
    )
    ca = cluster["cluster"].get("certificate-authority-data")
    require(
        cluster["cluster"] == {"server": site.server, "certificate-authority-data": ca}
        and ca
        and b"BEGIN CERTIFICATE" in base64.b64decode(ca, validate=True),
        "server and CA binding",
    )
    require(
        set(user["user"]) == {"token"} and user["user"]["token"].strip(), "scoped token required"
    )


def checked_evidence(inv, target, op, scope, now=None):
    site = inv.sites[target]
    require(inv.env != "production" and not inv.disconnected, "live access disabled")
    folder = CONTROL / target
    cfg = folder / "kubeconfig"
    for f in (CONTROL, folder, cfg, folder / f"approval-{op}.json"):
        require(
            f.stat().st_uid == 0 and not f.stat().st_mode & 0o022 and not f.is_symlink(),
            "controller-owned files required",
        )
    check_config(cfg, site)
    report = load(folder / f"approval-{op}.json")
    now = time.time() if now is None else now
    require(
        report["intent"] == digest(inv.model_dump())
        and report["target"] == target
        and report["action"] == op
        and report["database"] == scope,
        "unapproved scope or revision",
    )
    require(
        0 <= now - report["observed"] <= 300
        and now < report["expires"] <= report["observed"] + 900,
        "expired permission or observations",
    )
    checks = [
        "permission",
        "catalog_certified",
        "operator_group",
        "unprivileged_scc",
        "image_pull",
        "traffic",
        "quota",
        "storage_rwo",
        "eligible_zones",
        "rack_rbac",
    ]
    if op != "install":
        checks += [
            "crd_match",
            "webhooks",
            "csv_images",
            "service_account",
            "secret_keys",
            "trust",
            "monitoring",
        ]
    if op not in ("bootstrap", "install"):
        checks += [
            "quorum",
            "placement",
            "shard_separation",
            "survivor_capacity",
            "license",
            "identities",
            "app_network",
            "backup_encryption",
        ]
        from .operations import check_placement

        check_placement(report["nodes"], inv.policy)
    if op == "scale":
        checks += ["maintenance", "backup_fresh"]
    if op == "probe":
        checks += ["probe_authorized"]
    for key in checks:
        require(report["checks"].get(key) is True, "missing evidence " + key)
    require(all(isinstance(v, str) and v for v in report["olm"].values()), "invalid OLM identity")
    require(
        report["openshift"] == inv.policy.openshift and report["operator"] == inv.policy.operator,
        "version mismatch",
    )
    require(
        report["namespace_uid"] == site.namespace_uid and report["cluster_uid"] == site.cluster_uid,
        "wrong evidence identity",
    )
    for k, d in inv.catalog.items():
        if d.present(target) and (not scope or scope == k) and op not in ("bootstrap", "install"):
            topo = report["topology"][k]
            require(
                topo["writers"] == [d.writer] and topo["transition"] is False,
                "writer conflict or cutover in progress",
            )
            if d.protection == "replica-of":
                require(
                    topo["link"] is True
                    and topo["synced"] is True
                    and topo["syncer_tls"] is True
                    and topo["auth"] is True
                    and 0 <= topo["lag_ms"] <= d.rpo_seconds * 1000,
                    "replication evidence incomplete",
                )
            if op == "probe":
                require(
                    d.writer == target and "set" in d.at(target).commands,
                    "probe requires writable target",
                )
    return report


def intent(env, target, scope, op, context, check, variables):
    inv, docs, old = selection(env, target, scope, op, context)
    site = inv.sites[target]
    require(
        variables
        == [
            site.model_dump(),
            inv.policy.model_dump(),
            load(ROOT / "inventories" / env / "group_vars/redis_sites/catalog.yml")[
                "redis_catalog"
            ],
            dict(env=env, disconnected=inv.disconnected),
        ],
        "resolved variables differ from reviewed sources",
    )
    offline = op in OFFLINE or check
    summary = dict(
        target=target,
        server=site.server,
        context=context,
        namespace=site.namespace,
        rec=site.rec,
        intent=digest(inv.model_dump()),
        scope=scope or "site",
        mode="offline" if offline else "discovery",
    )
    run_scope = "cluster" if op in ("install", "bootstrap") else scope
    result = dict(
        policy=inv.policy.model_dump(),
        offline=offline,
        summary=summary,
        docs=docs,
        scope=run_scope,
        site=site.model_dump(),
        op=op,
        config=str(CONTROL / target / "kubeconfig"),
        folder=str(CONTROL / target),
        report={},
        probes=[],
    )
    if offline:
        summary.update(public_plan(plan(docs, old, run_scope, op)))
        if op == "install":
            summary["changes"] = []
            summary["unknown"] = (
                "certified catalog and manual Subscription require platform discovery"
            )
        summary["deferred"] = [
            "API identity and permissions",
            "OLM, quota, storage and capacity",
            "status, topology, recovery and application path",
        ]
    else:
        evidence = checked_evidence(inv, target, op, scope)
        result["olm"] = evidence["olm"]
        result["creates"] = evidence["approved_creates"]
        if op == "retire":
            d = inv.catalog[scope]
            summary.update(
                owner=d.owner,
                retention_days=d.backup.retention_days if d.backup else None,
                backup_owner=d.backup.owner if d.backup else None,
                access=d.user,
                dependencies=[identity(x) for x in docs if logical(x) == scope],
                sites=[d.writer, *d.links],
                endpoint=d.name + "." + site.domain,
                shared_storage="retain REC and PVCs",
            )
        result["deadline"] = min(evidence["expires"], evidence["observed"] + 300)
        result["queries"] = queries(site, evidence["olm"], op)
    for k, d in inv.catalog.items():
        if d.present(target) and (not run_scope or run_scope == k):
            result["probes"].append(
                dict(
                    id=k,
                    name=d.name,
                    host=d.name + "." + site.domain,
                    port=d.port,
                    prefix=d.prefix,
                    writer=d.writer == target,
                    replication=d.replication,
                    max_age=d.backup.max_age_seconds if d.backup else 0,
                    rpo=d.rpo_seconds,
                )
            )
    return result


def public_plan(p):
    return {k: v for k, v in p.items() if k != "apply"}


def queries(site, olm, op):
    ns = site.namespace

    def q(api, kind, name="", namespace=ns):
        return dict(api=api, kind=kind, name=name, namespace=namespace)

    olm_api = "operators.coreos.com/v1alpha1"
    queries = [
        q("v1", "Namespace", "kube-system", ""),
        q("v1", "Namespace", ns, ""),
        q("operators.coreos.com/v1", "OperatorGroup"),
        q(olm_api, "Subscription", olm["subscription"]),
        q(olm_api, "InstallPlan"),
    ]
    if op in ("bootstrap", "install"):
        queries.extend(
            [
                q("config.openshift.io/v1", "ClusterVersion", "version", ""),
                q("storage.k8s.io/v1", "StorageClass", site.storage_class, ""),
                q("v1", "Node", "", ""),
                q("v1", "ResourceQuota"),
                q("v1", "ServiceAccount", site.service_account),
                q("security.openshift.io/v1", "SecurityContextConstraints", "restricted-v2", ""),
            ]
        )
    if op == "install":
        return queries
    queries.append(q(olm_api, "ClusterServiceVersion", olm["csv"]))
    queries.append(q("app.redislabs.com/v1", REC))
    if op != "bootstrap":
        queries.extend(q("app.redislabs.com/v1alpha1", k) for k in (DB, ACL, ROLE, BIND))
    return queries


def subscription(run):
    olm = run["olm"]
    return dict(
        apiVersion="operators.coreos.com/v1alpha1",
        kind="Subscription",
        metadata=dict(namespace=run["site"]["namespace"], name=olm["subscription"]),
        spec=dict(
            name=olm["package"],
            source=olm["source"],
            sourceNamespace=olm["source_namespace"],
            channel=olm["channel"],
            startingCSV=olm["csv"],
            installPlanApproval="Manual",
        ),
    )


def discovery(run, results):
    site = run["site"]
    olm = run["olm"]
    require(
        len(results) == len(run["queries"]) and all(x["api_found"] for x in results),
        "required API missing",
    )
    system, ns, groups, subs, plans, *rest = [r["resources"] for r in results]
    require(
        len(system) == len(ns) == 1
        and system[0]["metadata"]["uid"] == site["cluster_uid"]
        and ns[0]["metadata"]["uid"] == site["namespace_uid"]
        and ns[0]["metadata"]["labels"].get(LABEL + "site") == site["context"],
        "cluster or namespace ownership mismatch",
    )
    require(
        len(groups) == 1 and groups[0]["spec"].get("targetNamespaces") == [site["namespace"]],
        "OperatorGroup must target only this namespace",
    )
    if run["op"] in ("install", "bootstrap"):
        from .platform import platform_checks

        platform_checks(site, run["policy"], rest[:6])
        rest = rest[6:]
    for install in plans:
        if install["status"]["phase"] != "Complete":
            require(
                install["spec"]["clusterServiceVersionNames"] == [olm["csv"]]
                and install["spec"]["approval"] == "Manual",
                "unexpected InstallPlan",
            )
            raise ValueError("pending InstallPlan requires independent review")
    sub = subscription(run)
    if subs:
        require(
            len(subs) == 1 and all(subs[0]["spec"].get(k) == v for k, v in sub["spec"].items()),
            "Subscription mismatch",
        )
    if run["op"] == "install":
        require(subs or identity(sub) in run["creates"], "Subscription creation not approved")
        return {
            "apply": [] if subs else [sub],
            "blocked": [],
            "changes": [] if subs else [{"create": identity(sub)}],
            "unmanaged": [],
        }
    require(subs and subs[0]["status"]["installedCSV"] == olm["csv"], "operator not installed")
    csv, *resources = rest
    require(len(csv) == 1 and csv[0]["status"]["phase"] == "Succeeded", "CSV unhealthy")
    docs = run["docs"][:1] if run["op"] == "bootstrap" else run["docs"]
    observed = [r for group in resources for r in group]
    outcome = plan(docs, observed, run["scope"], run["op"])
    if run["op"] in ("deploy", "scale", "bootstrap"):
        for item in outcome["changes"]:
            if "create" in item and (item["create"] not in run["creates"] or run["op"] == "scale"):
                outcome["blocked"].append(item["create"] + " creation not approved")
    if run["op"] != "bootstrap" and (not resources[0] or health(resources[0], docs[0]) != "ready"):
        outcome["blocked"].append("REC not Running")
    return outcome


def health(items, wanted):
    if not items:
        return "missing"
    obj = items[0]
    kind = wanted["kind"]
    meta = obj["metadata"]
    s = obj.get("status", {})
    if (
        s.get("specStatus") == "Invalid"
        or s.get("state") == "InvalidUpgrade"
        or s.get("lastActionStatus") == "failed"
    ):
        return "terminal"
    if plan([wanted], items)["changes"] or plan([wanted], items)["blocked"]:
        return "configuration differs"
    if kind == REC:
        return "ready" if s.get("state") == "Running" else "waiting for Running"
    if kind == BIND:
        return "ready"
    if not meta.get("generation") or s.get("observedGeneration") != meta["generation"]:
        return "stale generation"
    if kind == DB:
        if (
            s.get("status") != "active"
            or s.get("observedShardCount") != wanted["spec"]["shardCount"]
        ):
            return "waiting for active shards"
        if not any(
            e.get("host") and e.get("port") == wanted["spec"]["databasePort"]
            for e in s.get("internalEndpoints", [])
        ):
            return "endpoint unavailable"
        if not str(s.get("version", "")).startswith("8.2."):
            return "database version unknown"
    elif not s.get("uid"):
        return "waiting for access object"
    return "ready"

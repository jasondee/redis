"""Closed inventory contract. Check raw sources before Ansible can merge variables."""

import re
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[1]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,38}[a-z0-9]$")]
Positive = Annotated[int, Field(gt=0)]
Memory = Annotated[int, Field(ge=100)]
Command = Literal["get", "set", "del", "expire", "ttl", "ping", "mget", "pttl"]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k) for k, _ in node.value]
        require(all(isinstance(k, str) for k in keys), "keys must be strings")
        require(
            len(set(keys)) == len(keys), f"duplicate YAML key near line {node.start_mark.line+1}"
        )
        return super().construct_mapping(node, deep)


def load(path):
    try:
        raw = Path(path).read_text()
        require(
            not any(x in raw for x in ("{{", "{%", "{#", "-----BEGIN ")),
            "templates and credentials forbidden",
        )
        return yaml.load(raw, Loader=UniqueLoader)
    except yaml.YAMLError:
        raise ValueError(f"invalid YAML in {Path(path).name}") from None


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class Site(Contract):
    label: Literal["Primary DC", "Secondary DC"]
    context: Name
    server: str = Field(pattern=r"^https://[a-z0-9.-]+:[0-9]{2,5}$")
    cluster_uid: str = Field(pattern=r"^[a-zA-Z0-9-]{6,64}$")
    namespace: Name
    namespace_uid: str = Field(pattern=r"^[a-zA-Z0-9-]{6,64}$")
    rec: Name
    storage_class: Name
    domain: str = Field(pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
    worker_pool: Name
    service_account: Name
    license_secret: Name


class Policy(Contract):
    nodes: int = Field(ge=3)
    node_gib: int = Field(ge=8)
    cpu: int = Field(ge=2)
    disk_gib: Positive
    licensed_shards: Positive
    reserve_pct: int = Field(ge=15, le=70)
    db_version: Literal["8.2"]
    operator: Literal["8.2.6-24"]
    openshift: Literal["4.20"]
    image: Literal["8.2.6-52.24"]


class Backup(Contract):
    bucket: Name
    secret: Name
    interval_seconds: Literal[43200, 86400]
    offset_seconds: int = Field(ge=0)
    max_age_seconds: Positive
    retention_days: Positive
    encryption: Literal["SSE-KMS"]
    owner: Name


class Link(Contract):
    source_secret: Name
    ca_secret: Name
    client_secret: Name
    sni: str = Field(pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")


class Override(Contract):
    memory_mb: Memory | None = None
    commands: list[Command] | None = None


class Database(Contract):
    name: Name
    owner: Name
    workload: Literal["session", "cache"]
    port: int = Field(ge=10000, le=19999)
    memory_mb: Memory
    shards: Positive
    replication: bool
    persistence: Literal["disabled", "aofEverySecond", "aofAlways"]
    eviction: Literal["noeviction", "allkeys-lru"]
    tls: Literal[True]
    prefix: Name
    commands: list[Command]
    user: Name
    backup: Backup | None
    rto_seconds: Positive
    rpo_seconds: Positive
    ttl_seconds: Positive
    loss_policy: Literal["reauthenticate", "refetch"]
    monitoring: Literal["core", "extended"]
    modules: list[str]
    protection: Literal["local-only", "replica-of", "undecided"]
    writer: str
    links: dict[str, Link]
    overrides: dict[str, Override]

    def at(self, site):
        override = self.overrides.get(site, Override())
        return self.model_copy(update=override.model_dump(exclude_none=True))

    def present(self, site):
        return self.writer == site or site in self.links


class Inventory(Contract):
    env: Literal["qa", "sandbox", "production"]
    disconnected: bool
    sites: dict[str, Site]
    policy: Policy
    catalog: dict[Name, Database]

    def validate_policy(self):
        p = self.policy
        require(p.disk_gib >= p.node_gib * 5, "PVC below 5x memory policy")
        require(len(self.sites) == 2, "expected two explicit sites")
        for attr in ("label", "context", "server", "cluster_uid", "namespace_uid"):
            require(len({getattr(s, attr) for s in self.sites.values()}) == 2, "duplicate " + attr)
        for alias, site in self.sites.items():
            require(
                re.fullmatch(self.env + "_dc[12]", alias)
                and site.context.startswith(self.env + "-"),
                "environment/context mismatch",
            )
            require(site.namespace.startswith(self.env + "-"), "namespace mismatch")
            if not self.disconnected:
                require(
                    not any(
                        re.search(
                            r"(invalid|example|placeholder|dummy|sample|changeme|fictional|^fake)",
                            v,
                        )
                        for v in site.model_dump().values()
                    ),
                    "placeholder identity",
                )
        for id_, d in self.catalog.items():
            require(d.writer in self.sites, id_ + " unknown writer")
            require(d.tls is True, "TLS required")
            require(not d.modules, id_ + " no approved module/version matrix")
            require(d.protection != "undecided", id_ + " DR policy unresolved")
            peers = set(self.sites) - {d.writer} if d.protection == "replica-of" else set()
            require(
                set(d.links) == peers and set(d.overrides) <= peers | {d.writer},
                id_ + " invalid pairing",
            )
            for link in d.links.values():
                require(link.sni == d.name + "." + self.sites[d.writer].domain, id_ + " wrong SNI")
            if d.workload == "session":
                require(
                    d.eviction == "noeviction"
                    and d.replication
                    and d.persistence != "disabled"
                    and d.loss_policy == "reauthenticate"
                    and d.backup,
                    id_ + " session protection",
                )
            else:
                require(d.loss_policy == "refetch", id_ + " cache loss policy")
            if d.backup:
                b = d.backup
                require(b.offset_seconds < b.interval_seconds <= b.max_age_seconds, "backup window")
        for attr in ("port", "name", "prefix", "user"):
            require(
                len({getattr(d, attr) for d in self.catalog.values()}) == len(self.catalog),
                "duplicate database " + attr,
            )
        for site in self.sites:
            dbs = [d.at(site) for d in self.catalog.values() if d.present(site)]
            total = 0
            for d in dbs:
                require(d.memory_mb >= 100 * d.shards, "under 100 MB per shard")
                require(
                    len(set(d.commands)) == len(d.commands)
                    and {"ping", "get", "ttl"} <= set(d.commands),
                    "ACL requires probe commands without duplicates",
                )
                total += d.memory_mb * (2 if d.replication else 1)
            require(
                sum(d.shards * (2 if d.replication else 1) for d in dbs) <= p.licensed_shards,
                "licensed capacity exceeded",
            )
            require(
                total <= (p.nodes - 1) * p.node_gib * 1024 * (100 - p.reserve_pct) / 100,
                "insufficient surviving RAM",
            )
        return self


def read_inventory(path, env):
    path = Path(path)
    expected = {
        "hosts.yml",
        "group_vars/all/environment.yml",
        "group_vars/redis_sites/policy.yml",
        "group_vars/redis_sites/catalog.yml",
    }
    hosts = load(path / "hosts.yml")
    names = [env + "_dc1", env + "_dc2"]
    require(
        hosts
        == {
            "all": {
                "children": {
                    "redis_sites": {
                        "vars": {"ansible_connection": "local"},
                        "hosts": dict.fromkeys(names),
                    }
                }
            }
        },
        "inventory must contain just the two local site aliases",
    )
    expected.update(f"host_vars/{n}/site.yml" for n in names)
    require(
        {str(f.relative_to(path)) for f in path.rglob("*") if f.is_file()} == expected,
        "unexpected or missing inventory source",
    )
    data = {}
    for f, k in (
        ("all/environment", "redis_environment"),
        ("redis_sites/policy", "redis_policy"),
        ("redis_sites/catalog", "redis_catalog"),
    ):
        source = load(path / "group_vars" / (f + ".yml"))
        require(
            isinstance(source, dict) and set(source) == {k}, "unexpected group variable in " + f
        )
        data[k] = source[k]
    sites = {}
    for n in names:
        value = load(path / "host_vars" / n / "site.yml")
        require(set(value) == {"redis_site"}, "unexpected host variable")
        sites[n] = value["redis_site"]
    try:
        inv = Inventory(
            **data["redis_environment"],
            policy=data["redis_policy"],
            catalog=data["redis_catalog"],
            sites=sites,
        )
    except ValidationError as exc:
        raise ValueError(
            "invalid input at "
            + ", ".join(".".join(map(str, e["loc"])) for e in exc.errors(include_input=False))
        ) from None
    require(inv.env == env, "mixed inventory")
    return inv.validate_policy()

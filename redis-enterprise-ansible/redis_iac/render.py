"""Produce only fields owned by this project. Each database has its own access objects."""

import hashlib
import json
from functools import lru_cache

import yaml
from jsonschema import Draft7Validator

from .model import ROOT, require

REC = "RedisEnterpriseCluster"
DB = "RedisEnterpriseDatabase"
ACL = "RedisEnterpriseACL"
ROLE = "RedisEnterpriseRole"
BIND = "RedisEnterpriseRoleBinding"
USER = "RedisEnterpriseUser"
LABEL = "redis-iac.io/"
ZONE = "topology.kubernetes.io/zone"


def close_schema(node):
    if isinstance(node, dict):
        if "properties" in node and not node.get("x-kubernetes-preserve-unknown-fields"):
            node.setdefault("additionalProperties", False)
        for child in node.values():
            close_schema(child)
    if isinstance(node, list):
        for child in node:
            close_schema(child)


@lru_cache
def schemas():
    out = {}
    for line in (ROOT / "schemas/SHA256SUMS").read_text().splitlines():
        digest, path = line.split()
        raw = (ROOT / path).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digest, "schema checksum " + path)
        crd = yaml.load(raw, Loader=yaml.CSafeLoader)["spec"]
        version = next(v for v in crd["versions"] if v["storage"] and v["served"])
        schema = version["schema"]["openAPIV3Schema"]
        close_schema(schema)
        out[crd["names"]["kind"]] = (crd["group"] + "/" + version["name"], Draft7Validator(schema))
    return out


def validate_resource(doc):
    api, validator = schemas()[doc["kind"]]
    require(doc["apiVersion"] == api, "wrong resource version")
    for error in validator.iter_errors(doc):
        raise ValueError(f"{doc['kind']} schema error at {error.json_path}: {error.validator}")


def resource(site, kind, name, spec, id_, owner):
    doc = dict(
        apiVersion=schemas()[kind][0],
        kind=kind,
        metadata=dict(
            name=name,
            namespace=site.namespace,
            labels={
                LABEL + "managed": "ansible",
                LABEL + "id": id_,
                LABEL + "owner": owner,
                LABEL + "site": site.context,
            },
        ),
        spec=spec,
    )
    validate_resource(doc)
    return doc


def render(inv, target):
    site = inv.sites[target]
    p = inv.policy
    resources = dict(cpu=str(p.cpu), memory=f"{p.node_gib}Gi")
    rec = dict(
        nodes=p.nodes,
        securityContext=dict(resourceLimits=dict(allowAutoAdjustment=False)),
        serviceAccountName=site.service_account,
        createServiceAccount=False,
        persistentSpec=dict(
            enabled=True, storageClassName=site.storage_class, volumeSize=f"{p.disk_gib}Gi"
        ),
        nodeSelector={LABEL + "pool": site.worker_pool},
        rackAwarenessNodeLabel=ZONE,
        redisEnterpriseNodeResources=dict(requests=resources, limits=resources.copy()),
        redisEnterpriseImageSpec=dict(versionTag=p.image),
        dataInternodeEncryption=True,
        licenseSecretName=site.license_secret,
    )
    docs = [resource(site, REC, site.rec, rec, "cluster", "platform")]
    for id_, raw in sorted(inv.catalog.items()):
        require(id_ != "cluster", "reserved ID")
        if not raw.present(target):
            continue
        d = raw.at(target)
        spec = dict(
            redisEnterpriseCluster=dict(name=site.rec),
            databasePort=d.port,
            memorySize=f"{d.memory_mb}MB",
            shardCount=d.shards,
            replication=d.replication,
            rackAware=d.replication,
            evictionPolicy=d.eviction,
            persistence=d.persistence,
            redisVersion=p.db_version,
            tlsMode="enabled",
            dataInternodeEncryption=True,
            defaultUser=False,
        )
        if d.backup:
            b = d.backup
            spec["backup"] = dict(
                interval=b.interval_seconds,
                intervalOffset=b.offset_seconds,
                s3=dict(awsSecretName=b.secret, bucketName=b.bucket, subdir=f"{target}/{id_}"),
            )
        commands = set(d.commands)
        if target != d.writer:
            link = d.links[target]
            commands &= {"ping", "get", "mget", "ttl", "pttl"}
            spec.update(
                replicaReadOnly=True,
                replicaSources=[
                    dict(
                        replicaSourceType="SECRET",
                        replicaSourceName=link.source_secret,
                        serverCertSecret=link.ca_secret,
                        clientKeySecret=link.client_secret,
                        tlsSniName=link.sni,
                    )
                ],
            )
        acl = " ".join(["-@all", "~" + d.prefix + ":*"] + ["+" + c for c in sorted(commands)])
        for kind, body in [
            (DB, spec),
            (ACL, dict(acl=acl)),
            (
                ROLE,
                dict(
                    managementRole="None",
                    scopes=[dict(name=d.name, kind=DB)],
                    acl=dict(name=d.name, kind=ACL),
                ),
            ),
            (
                BIND,
                dict(roleRef=dict(name=d.name, kind=ROLE), subjects=[dict(name=d.user, kind=USER)]),
            ),
        ]:
            docs.append(resource(site, kind, d.name, body, id_, d.owner))
    return docs


def identity(doc):
    return doc["kind"] + "/" + doc["metadata"]["name"]


def logical(doc):
    return doc["metadata"].get("labels", {}).get(LABEL + "id")


def snapshot(inv):
    return {t: dict(site=s.model_dump(), objects=render(inv, t)) for t, s in inv.sites.items()}


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

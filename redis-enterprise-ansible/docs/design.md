# Inventory and ownership

The adjacent Redis projects are an Open Source course and a Compose lab. Neither owns Enterprise resources. No shared collection, CI or GitOps controller was present. This project assumes a single controller running Ansible on the application network. If Argo CD or another reconciler is introduced, stop connected jobs before transferring any fields. Never share a field manager.

## Variables

The YAML files in each inventory are an allowlist. A second source, duplicate key, expression, unknown field or conflicting resolved value is an error. Aliases select OpenShift targets with local execution. No SSH or gathered facts. Each role has argument specs. Cross-field validation lives in [model.py](../redis_iac/model.py).

| Scope | Inputs and defaults |
|---|---|
| group_vars/all | redis_environment.env and disconnected. Both required. |
| group_vars/redis_sites | redis_policy requires nodes, node_gib, cpu, disk_gib, licensed_shards, reserve_pct, db_version, image, operator and openshift. No sizing defaults. |
| host_vars | redis_site requires label, unique context, server, kube-system UID as cluster_uid, namespace and UID, REC, storage class, worker pool, endpoint domain, service account and license Secret name. |
| redis_catalog | Stable IDs map to name, workload, owner, port, memory_mb, shard count, local replication, persistence, eviction, TLS, prefix, commands, user, backup, objectives in seconds, application TTL, loss_policy, monitoring, modules, protection, writer, links and overrides. All explicit. Empty modules only until the version matrix is approved. |
| Overrides | At most memory_mb and commands per participating alias. Absent entries inherit the catalog value. A supplied command list replaces the whole list. No other deep merge. |
| Role defaults | redis_verify_retries 12 and redis_verify_delay 5 seconds. Static play settings can override these low-precedence defaults in a reviewed change. No free-form extra variables. |

Ansible normally gives a host variable precedence over a group variable. A host-level redis_policy could silently replace the entire dictionary. This loader rejects that shadowing. The resize example keeps the group value 512 and resolves the explicit qa_dc1 override 768 only after group loading. A standby override of [ping, get, ttl] drops set and all other commands. The renderer further restricts the standby to reads.

A writer is permanent desired state under the stable ID until an approved transition changes it. The site label never moves. Local-only means absence at the other site. A Replica Of pair requires the other alias under links with source_secret, ca_secret, client_secret and sni matching the source endpoint. Production cannot default to either topology.

## Review and promotion

Plans compare against reviewed/<environment>.yml. Export a candidate **separately** after verification from the repo root with the isolated interpreter. Review site identity and every changed object against the approved ticket and observed inventory. Publish the accepted baseline in a separate protected review. Never refresh a baseline merely to clear a block.

```bash
~/.cache/redis-build/venv/bin/python -c 'from redis_iac.model import read_inventory,ROOT; from redis_iac.render import snapshot; import yaml; print(yaml.safe_dump(snapshot(read_inventory(ROOT/"inventories/qa","qa")),sort_keys=False,explicit_start=True))'
```

Use the same immutable source revision and dependency hashes through sandbox, QA and production. Resolve each inventory independently, compare reviewed identity, run discovery and record approvals for each digest. A new environment needs a reviewed first baseline and explicit create list. A change to site identity or writer requires a migration review before activating the new baseline. Normal jobs cannot infer a delete, downgrade protection, rename a database or repair an ownership conflict.

| Team | Owns | Required evidence and blocked operation |
|---|---|---|
| OpenShift platform | Namespace, quota, RBAC, service accounts, SCC, DNS, ingress, traffic policy, OperatorGroup and certified catalog | API CA, context, server, UIDs, owner label, worker labels, OCP patch, catalog package, channel, CSV, image digests, webhook tests and exact manual InstallPlan review before install or bootstrap |
| DBA | REC specification, DB catalog, dedicated ACL, scoped role and binding | Measured peak and rebuild sizing, usable workers, shard placement, entitlement, renewal and storage headroom before bootstrap, deploy or scale |
| Operator | Redis processes, pods, services, storage claims, generated state and status | Reconciliation and CURRENT workload evidence before verification. No direct edits |
| Security and identity | RedisEnterpriseUser, emergency access, admin LDAPS and AD groups, external Secrets, PKI | Trust bundle, SANs, auth mode, revocation, mTLS support, Secret delivery and verified reload before access changes or data traffic |
| Application | Keyspace, command list, client routing and TTL | Session loss decision, cache budget, expiring writes, test identity and canary before launch |
| Storage and recovery | Class capabilities, S3 encryption, retention, recovery jobs | RWO, IOPS, headroom, bucket policy, restore proof, backup deadlines, RTO and RPO before protected use |
| Network and DR leads | Fencing authority, approved writer, route switch, distinct site dependencies | Explicit local-only or Replica Of decision per production ID, sync and exercise evidence before cutover |
| Monitoring | Scrape, events, alerts and delivery | Endpoint samples, relabels, watchdog, applicability and runbook routing before enrollment |
| Release engineering | Immutable runner, lock service, credential isolation and change approvals | Production inventory, controller policy and non-bypassable permissions before enabling production in a separately reviewed code change |

Treat the 10000–19999 application port range and 5x disk floor as local test policy. Validate actual allocation and conflicts on the target. Database MB, Kubernetes Gi quantities and Redis licensed shard counts are different measures. The example sizing is synthetic. No HA guarantee follows from the static estimates.

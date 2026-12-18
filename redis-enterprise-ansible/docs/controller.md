# Controller boundary

Only the packaged entry point is supported. The controller must run an immutable reviewed checkout under an isolated service identity. Do not give job submitters shell access, permission to supply extra variables, tags, environment, code, kubeconfigs, callbacks or execution images. A user able to edit and run arbitrary code with the service account already has its permissions. Production connected execution is disabled independently of inventory. There is no production execution credential here.

## Two layers of preflight

1. An external platform job attests to facts that the DB runner should not have permission to query. It writes read-only, short-lived evidence into a controller-owned mount. The job is outside this repository. Missing evidence stops the run.
2. Ansible verifies the configured API and resource state with explicit server, context, TLS validation and kubeconfig. Every connected job reads the kube-system UID, namespace UID and `redis-iac.io/site` label, single-namespace OperatorGroup, Subscription and InstallPlans. Except at install it also reads the selected CSV and REC. DB jobs list REDB, ACL, Role and RoleBinding. Install and bootstrap also check ClusterVersion, StorageClass, eligible Node labels, allocatable lower bounds, quota ceilings, the REC account and restricted-v2. External evidence must cover actual free resources and admissions. A pending plan stops the run even if its CSV name matches.

The supported controller uses a shared Linux lock directory at `/etc/redis-iac/locks`. Provision stable files named after each alias plus .lock, writable by the runner with no permission to replace them. Every connected job holds exclusive flock for its lifetime, sorted by alias for a pair. In multi-runner AAP use a global lease covering the full operation and approval window. Separate filesystems do not coordinate.

## Inputs outside source control

Provision `/etc/redis-iac/<alias>/` and its parent as root-owned directories. Each kubeconfig and approval file must be root-owned and immutable to the runner. Restrict read access to the corresponding job. No symlinks. Use a single-context kubeconfig with one cluster, embedded CA, a namespace-bound context and a short-lived scoped token. The context must match the inventory and be the only current context. No exec plugins, fallbacks, proxy settings, CA bypass or dynamic authentication. The runner drops ambient Kubernetes and Ansible environment settings.

Provision `approval-<action>.json` per request. Use the following controller contract. These are attestations, never flags in inventory.

| Field | Required value |
|---|---|
| target, action, database, intent | Alias, exact operation, stable ID or empty for site/platform, SHA-256 of canonical validated inventory shown in plan |
| observed, expires | UTC epoch seconds. Evidence at most 300 seconds old, expiry no later than 900 seconds from observation. Refresh before a new job. Writes recheck the earlier deadline. |
| cluster_uid, namespace_uid, openshift, operator | Match inventory. The identity anchor is the independently pinned kube-system namespace UID. |
| olm | subscription, package, source, source_namespace, channel and csv copied from approved certified catalog discovery. Validate version, manifests, image digests, scope and graph independently. |
| approved_creates | Exact Kind/name strings. Include each approved new object. An empty list blocks re-creation of missing state. |
| checks | Each applicable evidence key below must be true. Supply only after its check succeeds. |
| topology | Per stable ID, writers must contain exactly the desired alias and transition must be false. For Replica Of also require link, synced, syncer_tls, auth and lag_ms. For a new DB use the independently confirmed route reservation with no competing writer. |
| nodes | One entry per REC worker with worker, zone, ready, free_mb, disk_mb, slots and copies. Each protected copy has mb, disk_mb and peer_zone. Include actual reserved overhead, free licensed slots and all other tenants in the accounting. |

All jobs require permission, catalog_certified, operator_group, unprivileged_scc, image_pull, traffic, quota, storage_rwo, eligible_zones and rack_rbac. Check the specific service identity and verbs, available capacity, storage binding, registry pull, actual topology labels, operator node-list permission and necessary flows before restricting egress or ingress. Require the OLM catalog to match the release and validate every resource in its InstallPlan. A list of CSV names alone cannot attest to contents.

After install require crd_match, webhooks, csv_images, service_account, secret_keys, trust and monitoring. Verify installed schemas and versions, admission certificates and backend availability. Independently test DNS, TLS, discovery, telemetry delivery and secret propagation. No operator privileges are added.

DB jobs additionally require quorum, placement, shard_separation, survivor_capacity, license, identities, app_network and backup_encryption. Validate measured quorum, health of each required replica, placement by worker and zone, usable storage, rebuild overhead and licensed headroom. The local conservative placement check can reject a feasible alternative. It cannot infer missing measurements. Scale needs maintenance and backup_fresh. Probe needs probe_authorized. Obtain fresh approval after interruption. Never issue approvals while a cutover is in progress.

## Permissions and secrets

| Identity | Additional access beyond the reads above |
|---|---|
| Platform installer | Create/patch only the approved Subscription in its namespace. No InstallPlan approval. |
| Cluster bootstrap | Create/patch the REC. No StatefulSet, Pod or PVC writes. |
| Database controller | Create/patch approved REDBs, dedicated RedisEnterpriseACLs, RedisEnterpriseRoles and RedisEnterpriseRoleBindings. Use admission to enforce owner, scope and namespace. No Secret reads or installation rights. |
| Verification | Read-only OpenShift identity and a dedicated synthetic Redis identity in the application network. A distinct job can authorize a short-lived writer probe. |
| Security | Provision RedisEnterpriseUser and bind a synthetic identity to equivalent ACLs through independently owned resources. Manage emergency admin separately. No default Redis user. |

Deliver license under key `license`. S3 Secret keys are `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. Replica source Secret key is `uri`, CA/server certificate key `tls.crt`, client pair `tls.crt` and `tls.key` with complete chain. Keep URI contents out of the job. Check handoff from the chosen vault, Secret revision, actual credential reload and retirement of old credentials independently.

For each DB, mount ca.pem, username, password and the exact synthetic canary bytes under the alias directory and stable ID. Add client.pem and client.key together for an approved mTLS endpoint. The synthetic identity must have a known key at `<prefix>:iac:canary` and no access to the outside-iac prefix. Arrange independent seeding after first provisioning. Before seeding, application verification will fail and can be resumed safely. Use a separate synthetic prefix reservation and never copy real records into this check.

Connected commands use a restricted callback and discard unsolicited module output, including raw exception bodies. Verbosity only increases offline detail. Keep the controller filesystem, temporary directory and execution logs isolated. Do not turn fact caching, callback plugins or remote job artifacts on for this role.

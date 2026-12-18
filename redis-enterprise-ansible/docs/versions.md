# Test matrix and API provenance

This is a reproducible test choice. It does not certify a production combination or prove that a particular OpenShift catalog currently offers the build.

| Component | Test selection | Basis |
|---|---|---|
| OpenShift | 4.20, Kubernetes 1.33 | [Redis supported distributions](https://redis.io/docs/latest/operate/kubernetes/reference/supported_k8s_distributions/) lists 4.20 for this release family. Record the exact platform patch in controller approval. |
| Certified Redis Enterprise Operator | 8.2.6-24, single namespace | [OperatorHub procedure](https://redis.io/docs/latest/operate/kubernetes/deployment/openshift/openshift-operatorhub/) and [maintenance notes](https://redis.io/docs/latest/operate/kubernetes/release-notes/8-2-6-releases/8-2-6-24-november2026/). Require external catalog, package, channel, exact CSV and image digest verification. No channel guess or automatic upgrade. |
| Redis Software | 8.2.6-52, image tag 8.2.6-52.24 | Same maintenance notes. For OLM, confirm actual certified images and digest mappings before use. |
| Database | 8.2 prefix, expected bundled 8.2.1 | [Redis Software release notes](https://redis.io/docs/latest/operate/rs/release-notes/rs-8-2-releases/rs-8-2-6-52/) and [REDB version selector](https://redis.io/docs/latest/operate/kubernetes/reference/api/redis_enterprise_database_api/). The CR selects a major.minor line. |
| Controller | CPython 3.12, ansible-core 2.19.7, kubernetes.core 6.3.0, kubernetes 33.1.0 | [Kubernetes module](https://docs.ansible.com/projects/ansible/latest/collections/kubernetes/core/k8s_module.html), [inventory](https://docs.ansible.com/projects/ansible/latest/inventory_guide/intro_inventory.html), [check mode](https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_checkmode.html). See requirements.txt and collections/requirements.yml. |
| Monitoring | Prometheus 3.5.0 Linux amd64 | Upstream tarball SHA-256 in run from [release checksums](https://github.com/prometheus/prometheus/releases/download/v3.5.0/sha256sums.txt). |

## CRD inputs

The unmodified upstream files are from [RedisLabs/redis-enterprise-k8s-docs v8.2.6-24](https://github.com/RedisLabs/redis-enterprise-k8s-docs/tree/v8.2.6-24/crds). [SHA256SUMS](../schemas/SHA256SUMS) pins the exact contents. Each name below links to the source.

| Resource | Version | Input |
|---|---|---|
| Cluster | app.redislabs.com/v1 | [rec_crd.yaml](https://raw.githubusercontent.com/RedisLabs/redis-enterprise-k8s-docs/v8.2.6-24/crds/rec_crd.yaml) |
| Database | app.redislabs.com/v1alpha1 | [redb_crd.yaml](https://raw.githubusercontent.com/RedisLabs/redis-enterprise-k8s-docs/v8.2.6-24/crds/redb_crd.yaml) |
| ACL | app.redislabs.com/v1alpha1 | [reacl_crd.yaml](https://raw.githubusercontent.com/RedisLabs/redis-enterprise-k8s-docs/v8.2.6-24/crds/reacl_crd.yaml) |
| Role | app.redislabs.com/v1alpha1 | [rerole_crd.yaml](https://raw.githubusercontent.com/RedisLabs/redis-enterprise-k8s-docs/v8.2.6-24/crds/rerole_crd.yaml) |
| RoleBinding | app.redislabs.com/v1alpha1 | [rerolebinding_crd.yaml](https://raw.githubusercontent.com/RedisLabs/redis-enterprise-k8s-docs/v8.2.6-24/crds/rerolebinding_crd.yaml) |
| User (external reference) | app.redislabs.com/v1alpha1 | [reuser_crd.yaml](https://raw.githubusercontent.com/RedisLabs/redis-enterprise-k8s-docs/v8.2.6-24/crds/reuser_crd.yaml) |

The renderer checks the served storage schema, closes declared objects to unknown properties and preserves declared maps. Kubernetes admission, CEL, defaults, feature flags and reconciliation still require the operator. The Subscription uses the OLM v1alpha1 API. Platform objects are outside this schema set.

Use [scoped ACLs](https://redis.io/docs/latest/operate/kubernetes/security/access-control/manage-acls/) and role bindings. The REDB rolesPermissions field is deprecated. The [Replica Of documentation](https://redis.io/docs/latest/operate/kubernetes/re-databases/replica-redb/) describes source Secrets and SNI. The pinned REDB schema documents creation-only replicaReadOnly, and observedGeneration records handling, which can precede completed asynchronous work. The [cluster state](https://redis.io/docs/latest/operate/kubernetes/upgrade/upgrade-redis-cluster/) and [database state](https://redis.io/docs/latest/operate/kubernetes/re-databases/db-controller/) checks are distinct. Confirm default admission settings and status samples in disposable testing.

The [OpenShift upgrade instructions](https://redis.io/docs/latest/operate/kubernetes/upgrade/upgrade-olm/) recommend unprivileged operation for this release. Automatic limit adjustment would require special privileges. This profile explicitly disables it and expects restricted-v2. The shipped custom SCC manifest is not a prerequisite for this profile.

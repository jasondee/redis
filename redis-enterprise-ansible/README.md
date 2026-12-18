# Redis Enterprise on OpenShift

Local development project. QA and sandbox are disconnected two-site examples. Production is intentionally incomplete and the runner refuses connected production jobs. No inventory is selected by default.

Use a Linux x86-64 controller with Python 3.12, OpenSSL, curl and Bash. From this directory in Ubuntu or WSL run

```bash
bash run setup
bash run test
bash run plan -i sandbox --limit sandbox_dc1 --context sandbox-dc1
bash run plan -i qa --limit qa_dc1 --context qa-dc1 --db reference -v
bash run deploy -i qa --limit qa_dc1 --context qa-dc1 --db reference --check --diff
```

Setup downloads isolated dependencies into `~/.cache/redis-build`. Test uses local fixtures and loopback TLS. The PR workflow runs those same commands. Use `bash run` as the entry point. A raw Ansible limit can silently match zero hosts.

## Add a database

Add a unique ID under `redis_catalog` in [QA catalog](inventories/qa/group_vars/redis_sites/catalog.yml). Use a new name, port, owner, key prefix and dedicated user. Keep the reviewed baseline unchanged during review. Run the QA plan without `--db` to inspect the whole site. Use `-v` to see the objects.

The checked-in QA example starts from [one session DB](tests/fixtures/qa/before.yml). The plan targets `qa_dc1`, Primary DC, API `https://api.qa-dc1.invalid:6443`, namespace `qa-redis`, REC `rec-qa-dc1`. Expect these creates only.

```diff
+ RedisEnterpriseDatabase/reference-cache
+ RedisEnterpriseACL/reference-cache
+ RedisEnterpriseRole/reference-cache
+ RedisEnterpriseRoleBinding/reference-cache
```

The [resize fixture](tests/fixtures/qa/resized.yml) raises just its Primary DC memory from 512MB to 768MB. Test compares all resources at both sites. For another session database, use the session policy and a separate backup prefix, identity and credentials.

## Connected operation

Only on an approved disposable controller with the [required inputs](docs/controller.md), run the following commands from the reviewed revision. They fail closed with the shipped inventory.

```bash
bash run preflight -i sandbox --limit sandbox_dc1 --context sandbox-dc1 --db reference
bash run deploy -i sandbox --limit sandbox_dc1 --context sandbox-dc1 --db reference
bash run verify -i sandbox --limit sandbox_dc1 --context sandbox-dc1 --db reference
bash run drift -i sandbox --limit sandbox_dc1 --context sandbox-dc1 --db reference
```

Start with the site, resource and last safe condition in the recap. Check [on-call procedures](docs/operations.md) before retrying. A healthy deployment requires operator status and an application-network TLS, authentication, allowed read and denied read check. The optional write probe needs separate approval.

- [Inventory, ownership and production decisions](docs/design.md)
- [Pinned versions and schema provenance](docs/versions.md)
- [Monitoring and integration gaps](docs/monitoring.md)
- [Disposable integration tests](tests/integration/README.md)

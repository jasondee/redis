# Operations

Use the commands from the README with an exact inventory, alias and context. DB jobs take one stable ID. Always run offline plan and inspect the target before requesting a connected job. The catalog is the only writer for the desired DB configuration.

## Provision and resize

1. Platform verifies traffic, quota, storage, namespaced OLM scope, SCC and service account. A platform-owned operator can be used after discovery. The optional install job only creates a manual Subscription. Inspect the full generated InstallPlan separately and stop on unrelated resources or version differences. Never accept a pending upgrade from a routine job.
2. Run bootstrap separately for the approved REC. Verify Running, deployment and operator health, PVCs, node placement, license and failure domains. A REC has no generation handshake in this schema. Require current external placement evidence before any database work.
3. Add one catalog ID, inspect the offline plan, obtain current preflight and provision with deploy. The runner compares owned fields, skips matching objects and uses server-side apply without force. Any dependency conflict stops subsequent writes. Inspect the existing object and owner before retry. Never clear an error by deleting it.
4. Confirm current-generation active REDB, endpoint, version, observed shard count and replica sync. Validate the ACL and scoped role UIDs. Role binding has no ready condition in this schema. Use the application probe for effective access. Failure before external canary seeding is expected. Verify again after seeding and after the first scheduled backup. Verify and drift are read-only. Drift reports differences without repair. Its exit code describes discovery, so inspect blocked and changes.
5. Increase only memory_mb, review growth and rebuild reserve, then request scale during a maintenance window. Deploy blocks resizing. Shrinks, topology changes, resharding, replacement, protection reductions, version, license and ACL edits require separate migration review. Keep the old endpoint and data until verification passes. Do not enable a new destination just because the API accepted it.

A session uses noeviction, local replication and AOF. Under pressure plan for failed writes, expiry and reauthentication after loss. The application must set TTL on every write. A reference cache can evict and repopulate. A missed cache hit and a lost session have different consequences. The standalone probe only writes on a confirmed writer under an expiring approval. It uses a random NX key, a five-second TTL, a read and expiry verification. Check mode never invokes it.

## Backup and isolated restore

Persistence, replication and recoverable copies are separate. REDB schedules S3 backups per site and ID. Set encryption enforcement, TLS-only transport, access policy, retention and deletion protection at the bucket. The backup job in this project checks the last successful timestamp and failure evidence. It does not start a backup. An on-demand export belongs to the approved backup operator.

Use the read-only maintenance gate for actions with an external owner. For example, from an approved sandbox controller run

```bash
bash run gate restore -i sandbox --limit sandbox_dc1 --context sandbox-dc1 --db sessions
```

The gate reads a controller-owned `<operation>.json` in that alias directory. Supply database, site, operation, started, observed, window_end, approved, healthy and the ordered completed step list defined in [operations.py](../redis_iac/operations.py). Times are epoch seconds, observations at most 60 seconds old. For maintenance and retirement, supply verified with a true observation for every completed step. Append a step only after the owner independently verifies it. Rerun to obtain the next stop point. The gate does not execute external steps or grant authority. Keep the associated controller lease and freeze throughout the workflow. An empty, stale or ambiguous observation must stop the exercise.

For restore, reserve a new isolated namespace and destination with no routes or consumer credentials. Verify absence of any target before import, retain target_empty_at_start evidence and stop if occupied. Use the release-supported [database import procedure](https://redis.io/docs/latest/operate/rs/databases/import-export/import-data/) with every shard file from one snapshot. Confirm synthetic bytes and TTL against the original expiry, taking elapsed time into account. Record measured recovery point and elapsed time. Do not repeat import after a partial failure. Quarantine the destination, diagnose and provision a different empty one. Cleanup requires separate authorization and retention review.

Recover configuration from the exact reviewed revision. Restore namespace and storage dependencies, OLM and certificate trust, vault bindings, licensing and REC health first. Restore access identities and DB definitions before isolated data validation. Reopen client routes only after independent application confirmation.

## Replica Of and writer transitions

Run readiness on a configured pair. It resolves and locks both aliases, checks the desired direction, source status and fresh lag against RPO, and reads from both application paths. A local-only DB is ineligible. The source must support validated syncer authentication, trust and SNI. Active-Active requires its own design. The standby has read-only access and a creation-only replicaReadOnly flag. Do not assume that clearing replicaSources or changing that flag promotes it.

1. Start failover, failback or drill with the **destination** alias in the maintenance gate. Freeze reconciliation and record approved from, to, routing owner, observed writers, last sync and RPO exposure. Check for two writers. A lost API session is insufficient evidence.
2. Require a fence at ingress and the application writers. Record zero writers and independent fencing when the old site is unreachable. This conservative profile also requires a healthy authenticated link and completed sync before promotion. If either is missing, stop and escalate to recovery leadership.
3. Have the DBA perform the vendor-approved promotion or migration for the exact release. There is no verified in-place promotion adapter in this build. Stop if no procedure is approved. Record the sole new writer before moving the endpoint. Keep the old site fenced on any ambiguity.
4. Network ownership moves the route. Verify application access and measured recovery time. Keep traffic closed on failure. Persist the new writer, reverse the link definition in a reviewed cutover revision, rebaseline both sites and refresh controller evidence. A normal job must never perform that reversal.
5. Rebuild the former writer from the new source, resync and prove protection and standby denial. Release the freeze only after both sides agree. Failback is another approved transition with rebuilt_from evidence, never a retry of promotion. Preserve the original approved direction in the change journal until the final revision is activated.

## Planned changes and retirement

For upgrade, scale-cluster, license, certificates, credentials and directory gates require fresh_backup, compatible and reconciliation_frozen. At each step check health and time left. Pause on a failed check and preserve the last known working credential, trust chain or route. Resume from independent observations.

- Check vendor upgrade paths for **both** versions. Upgrade operator and admission dependencies first, then REC, then DB versions in supported order. The selected test release excludes direct OpenShift upgrades from 8.0.20-31, 7.22.2-51 and 7.8.6-24. Treat unsupported rollback as restore into a compatible parallel environment with vendor support.
- Cluster expansion needs scheduling, storage and license reserve before growth. Observe rebalance and separation before reopening changes. License rotation requires secure handoff and observed new entitlement. No inline license material.
- For certificates, inventory admin, client, syncer, monitoring and supported internal paths separately. Check SAN, chain, expiry and endpoint-specific mTLS. Trust both CAs during rotation. Confirm reload and new client connections before removing old trust. Do not assume Secret replacement reloads Redis.
- For credentials, stage new credentials, verify application refresh and reconnection, revoke old access and test denial. For AD over LDAPS, independently verify emergency login before and after directory changes. Verify CA and hostname, least-privilege group mapping, allowed and denied synthetic members, group removal and revocation. No admin authentication mutation is implemented.
- Run retire for the dependency report, then decommission for ordered checks. Review owners, producer and consumer routes, all replicas, ACLs, backup deadlines, retention obligations and restore evidence. Removal, DNS changes, object deletion, storage reclamation and Secret retirement are separate approved changes.

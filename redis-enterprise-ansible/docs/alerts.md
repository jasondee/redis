# Alert response by ID

See the [catalog](../monitoring/catalog.csv) for scope, source, timing and thresholds. Each rule needs the following evidence before use.

## RE-01

Check DNS, certificate trust, PING and canary. Confirm read-only versus full coverage.

Application agent needs read-path results and separate writer coverage.

## RE-02

Compare membership with both site records and verify quorum independently.

Topology observer must verify majority and compare expected members.

## RE-03

Check every primary and its peer. Pause maintenance during a rebuild.

Shard observer needs promotability, duration and failed failover events.

## RE-04

Confirm source selection, SNI, syncer login and initial sync before considering promotion.

Sync observer must confirm source identity and completed initial sync.

## RE-05

Compare fresh lag with the RPO. Stop cutover on an unknown or breached reading.

Sync observer must convert lag ms to seconds and supply the approved RPO.

## RE-06

Check shard limits and OOM errors. Check eviction policy before resizing.

Capacity observer must join usage and configured limit and count OOM errors.

## RE-07

Separate read and write traffic and inspect nonempty one-minute latency windows.

Endpoint observer needs nonempty read/write histograms in milliseconds.

## RE-08

Find the shard, inspect persistence work and correlate application latency.

Verify v2 thread labels and relabel one resource per shard before use.

## RE-09

Check each PVC and rewrite space. Escalate before exhausting temporary storage.

Storage observer needs PVC free space and applicable AOF rewrite errors.

## RE-10

Check the configured method, last write and rewrite outcome before retrying.

Persistence observer needs method-specific fsync and last job results.

## RE-11

Locate the newest usable copy and last isolated restore. Escalate a recovery gap.

Backup owner must export due time, usable recovery point and restore results.

## RE-12

Check finite limits, connection pools and actual capacity rejections.

Connection observer needs finite limits and rejection duration.

## RE-13

Compare primary eviction deltas with workload budgets and distinguish expiry.

Primary counters need an approved per-workload budget and retain flag.

## RE-14

Inspect termination UID, reason and maintenance history before counting replacements.

Event stream must deduplicate OOM events by pod UID and exclude maintenance.

## RE-15

Identify the fingerprint, affected clients and remaining trust overlap. Remind at 30 and 14 days.

Certificate inventory must probe each SAN and fingerprint across trust paths.

## RE-16

Check authentication method, unique failures and directory connectivity without logging credentials.

Audit pipeline must deduplicate failures and measure LDAPS downtime.

## RE-17

Check sample size and compare the busiest primary with mean traffic and application impact.

Sampler must skip idle periods and single-shard ratios and join latency.

## RE-18

Verify warm-up, minimum lookups, cache invalidations and origin latency.

Cache observer requires warm-up and at least 100 lookups per five minutes.

## RE-19

Recompute each failure scenario with current placement and license constraints.

Capacity observer must simulate every loss with license and rack constraints.

## RE-20

Check CSV, deployment availability and current generation before retrying.

Controller observer must match generation and compare deployment replicas.

## RE-21

Run drift, inspect the owning revision and freeze changes if protection fell.

Audit observer must compare owned fields with the approved revision.

## RE-22

Confirm the actual entitlement and renewal deadline with the license owner.

License owner must supply entitlement, expiry and finite shard class limits.

## RE-23

Compare the expected targets with independent heartbeats before diagnosing Redis.

Independent watchdog must export age since success or enrollment.

## RE-24

Check last rehearsal evidence and book a retry through the DR coordinator.

DR coordinator must export exercise deadlines and measured recovery times.

# Monitoring contract

The [catalog](../monitoring/catalog.csv) is the sole maintained source for IDs, names, scopes, inputs, proposed thresholds, independent holds and derivations. The compiler accepts only identifiers, integer comparisons, Boolean constants, parentheses and conjunctions. Unknown syntax stops compilation. No code evaluation. The [ID guide](alerts.md) provides per-alert first checks. From the isolated environment run

```bash
python monitoring/build.py core
python monitoring/build.py extended --guide
python -m monitoring.enroll -i qa --limit qa_dc1 --context qa-dc1
```

Choose one profile per monitored population. Core includes RE-01 through RE-12 plus RE-23. Extended includes all 24 with one RE-23. Both require independent collection and notification watchdogs. Do not load both groups for the same population. Metric ownership, exporter deployment, relabeling, logging and dashboard systems are unconfirmed. No ServiceMonitor or PrometheusRule is installed.

## Before enrollment

Verify the release and the [v2 metrics endpoint](https://redis.io/docs/latest/operate/rs/monitoring/metrics_stream_engine/) on the [dedicated Prometheus service](https://redis.io/docs/latest/operate/kubernetes/re-clusters/connect-prometheus-operator/) using HTTPS, port 8070 and path /v2. Confirm service labels, scrape selectors, auth, permissions, TLS chain and hostname from the actual collector. Capture sanitized metric names, HELP, TYPE, units, label sets and update intervals. Confirm the transition mapping against [Redis's metric reference](https://redis.io/docs/latest/operate/rs/references/metrics/prometheus-metrics-v1-to-v2/). Block enrollment until these match. Never disable validation to work around the certificate.

The example consumes a **custom observer contract**. Except for the documented main-thread counter, all redis_iac_* series need external producers. Missing measurements are unknown. Never assume these series come from Redis. At 15-second intervals provide exactly one current gauge per site, resource, id and signal. Use the operand names in the CSV for signal, 0 or 1 for Booleans, seconds for durations and percentages on a 0–100 scale. Export redis_iac_signal for each derivation, and redis_iac_enabled with value 1 per applicable site, resource and id. Use the eligibility output as an upper bound. Narrow it by actual scope and feature. Do not expose a stale cached value with a new timestamp. Omit unsupported, idle and inapplicable series. RE-05 uses the approved rpo_s gauge in place of the proposed critical cutoff. Review the warning and its hold against the objective before enabling it.

For RE-08 relabel the v2 redis-server thread counters by site and unique shard resource. Require user and system CPU seconds, one of each, at least three samples per mode and fresh data. Rate each counter before summing. One busy thread corresponds to one core. Check for a hot shard even on an idle worker. Separate background work, compare sustained saturation with RE-07 latency and RE-01 application impact before paging. Tune with the workload owner. Use the cache hit helper on reset-corrected five-minute deltas only after warm-up.

For RE-23 an independent observer must supply sample_age_s per expected target from enrollment or last success, even if no scrape has ever succeeded. Do not gate it on redis_iac_enabled. Monitor that observer and delivery independently outside this Prometheus. For other IDs, a 45-second freshness cutoff suppresses stale observations. This does not prove recovery. Record whether RE-01 exercised only authenticated reads. Writing requires a separately authorized job, never a monitoring-triggered promotion or synthetic write.

The example evaluates every 15 seconds. Warning and critical each start at the first matching evaluation. Prometheus can have both firing. [Alertmanager inhibition](../monitoring/alertmanager.yml) suppresses the warning notification for equal site, resource and ID. Configure real receivers separately. The 15-second keep_firing_for interval approximates two successive healthy evaluations with a continuous 15-second cadence. Missing series, jitter or a restart can also expire an alert. A successful job retry must update the last result at its source. Inspect RE-23 before declaring recovery. See [Prometheus timing](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/).

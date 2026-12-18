"""Compile a small comparison grammar into PromQL. The catalog is data only."""

import argparse
import csv
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
# Contract for an independent observer. Redis does not export these derived gauges.
GAPS = [
    "Application agent needs read-path results and separate writer coverage.",
    "Topology observer must verify majority and compare expected members.",
    "Shard observer needs promotability, duration and failed failover events.",
    "Sync observer must confirm source identity and completed initial sync.",
    "Sync observer must convert lag ms to seconds and supply the approved RPO.",
    "Capacity observer must join usage and configured limit and count OOM errors.",
    "Endpoint observer needs nonempty read/write histograms in milliseconds.",
    "Verify v2 thread labels and relabel one resource per shard before use.",
    "Storage observer needs PVC free space and applicable AOF rewrite errors.",
    "Persistence observer needs method-specific fsync and last job results.",
    "Backup owner must export due time, usable recovery point and restore results.",
    "Connection observer needs finite limits and rejection duration.",
    "Primary counters need an approved per-workload budget and retain flag.",
    "Event stream must deduplicate OOM events by pod UID and exclude maintenance.",
    "Certificate inventory must probe each SAN and fingerprint across trust paths.",
    "Audit pipeline must deduplicate failures and measure LDAPS downtime.",
    "Sampler must skip idle periods and single-shard ratios and join latency.",
    "Cache observer requires warm-up and at least 100 lookups per five minutes.",
    "Capacity observer must simulate every loss with license and rack constraints.",
    "Controller observer must match generation and compare deployment replicas.",
    "Audit observer must compare owned fields with the approved revision.",
    "License owner must supply entitlement, expiry and finite shard class limits.",
    "Independent watchdog must export age since success or enrollment.",
    "DR coordinator must export exercise deadlines and measured recovery times.",
]


def ruleset(profile):
    with (ROOT / "catalog.csv").open() as f:
        rows = list(csv.DictReader(f))
    if [r["id"] for r in rows] != [f"RE-{n:02}" for n in range(1, 25)]:
        raise ValueError("catalog IDs must be unique and ordered")
    return [r for n, r in enumerate(rows, 1) if profile == "extended" or n <= 12 or n == 23]


def expression(text, id_):
    tokens = re.findall(r"\w+|==|!=|<=|>=|[<>()]", text)
    if "".join(tokens) != text.replace(" ", ""):
        raise ValueError("invalid catalog syntax")

    def pop():
        if not tokens:
            raise ValueError("incomplete comparison")
        return tokens.pop(0)

    def term():
        name = pop()
        if name == "(":
            body = combine("or")
            if pop() != ")":
                raise ValueError("unclosed group")
            return "(" + body + ")"
        op = pop()
        rhs = pop()
        if op not in ("==", "!=", ">", ">=", "<", "<="):
            raise ValueError("invalid comparison")

        def signal(n):
            if not re.fullmatch(r"[a-z][a-z0-9_]*", n):
                raise ValueError("invalid signal")
            m = f'redis_iac_signal{{id="{id_}",signal="{n}"}}'
            return f"max by (site,resource) ({m} and (time() - timestamp({m}) < 45))"

        if rhs in ("True", "False"):
            rhs = str(int(rhs == "True"))
        if id_ == "RE-05" and rhs == "30":
            rhs = "rpo_s"
        return "(" + signal(name) + " " + op + " " + (rhs if rhs.isdigit() else signal(rhs)) + ")"

    def combine(op):
        read = term if op == "and" else lambda: combine("and")
        body = read()
        while tokens and tokens[0] == op:
            pop()
            body += f" {op} " + read()
        return body

    result = combine("or")
    if tokens:
        raise ValueError("trailing input")
    return result


def build(profile):
    cpu = 'namedprocess_namegroup_thread_cpu_seconds_total{mode=~"user|system",threadname="redis-server",resource!="",site!=""}'
    fresh = f"count_over_time({cpu}[1m]) >= 3 and time() - timestamp({cpu}) < 30"
    expr = f"100 * sum by (site,resource) (rate({cpu}[1m]) and ({fresh}))"
    expr += f" and count by (site,resource) ({fresh}) == 2"
    rules = [
        dict(record="redis_iac_signal", labels=dict(signal="shard_cpu_pct", id="RE-08"), expr=expr)
    ]
    for row in ruleset(profile):
        id_ = row["id"]
        for severity, delay in [("warning", "warn_seconds"), ("critical", "critical_seconds")]:
            condition = expression(row[severity], id_)
            if id_ != "RE-23":
                active = f'redis_iac_enabled{{id="{id_}"}}'
                condition = f"({condition}) and on(site,resource) ({active} == 1 and time() - timestamp({active}) < 45)"
            rules.append(
                {
                    "alert": "Redis" + id_.replace("-", "") + severity.title(),
                    "expr": condition,
                    "for": row[delay] + "s",
                    "keep_firing_for": "15s",
                    "labels": {"severity": severity, "id": id_},
                    "annotations": {
                        "summary": row["name"],
                        "runbook": "docs/alerts.md#" + id_.lower(),
                    },
                }
            )
    return {"groups": [dict(name="redis-" + profile, interval="15s", rules=rules)]}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("profile", choices=["core", "extended"])
    p.add_argument("--guide", action="store_true")
    args = p.parse_args()
    if args.guide:
        for row, gap in zip(ruleset("extended"), GAPS):
            print("##", row["id"], "\n")
            print(row["name"], "·", row["scope"], "·", row["source"], "\n")
            print(row["derivation"], "\n")
            print("Required integration.", gap, "\n")
    else:
        print(yaml.safe_dump(build(args.profile), sort_keys=False, width=150))

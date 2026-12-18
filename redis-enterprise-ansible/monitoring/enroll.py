"""Per-database feature eligibility for the platform observer. No API calls."""

import argparse
import json

from monitoring.build import ruleset
from redis_iac.control import selection


def eligible(db, maintenance=False):
    ids = {row["id"] for row in ruleset(db.monitoring)}
    if db.protection == "local-only":
        ids.difference_update({"RE-04", "RE-05", "RE-24"})
    if db.backup is None:
        ids.discard("RE-11")
    if not db.replication:
        ids.discard("RE-03")
    if db.persistence == "disabled":
        ids.discard("RE-10")
    if db.workload != "cache":
        ids.discard("RE-18")
    if maintenance:
        ids.discard("RE-14")
    return sorted(ids)


def cache_hit_percent(hits, misses, warm):
    if min(hits, misses) < 0 or not warm or hits + misses < 100:
        return None
    return 100 * hits / (hits + misses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", required=True, choices=["qa", "sandbox"])
    parser.add_argument("--limit", required=True)
    parser.add_argument("--context", required=True)
    a = parser.parse_args()
    inv, _, _ = selection(a.i, a.limit, "", "plan", a.context)
    print(
        json.dumps({k: eligible(d) for k, d in inv.catalog.items() if d.present(a.limit)}, indent=2)
    )

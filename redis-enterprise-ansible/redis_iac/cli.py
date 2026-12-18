import argparse
import os
import subprocess
import sys

from .control import (
    CONTROL,
    OFFLINE,
    READS,
    WRITES,
    checked_evidence,
    locked,
    selection,
)
from .model import ROOT, require


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("operation", choices=sorted(OFFLINE | READS | WRITES))
    parser.add_argument("-i", "--inventory", required=True, choices=["qa", "sandbox", "production"])
    parser.add_argument("--limit", required=True)
    parser.add_argument("--context", required=True)
    parser.add_argument("--db", default="")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--diff", action="store_true")
    parser.add_argument("-v", action="count", default=0)
    args = parser.parse_args()
    env, target, scope, op = args.inventory, args.limit, args.db, args.operation
    for arg in ("--limit", "--inventory", "-i", "--context", "--db"):
        require(sum(a.split("=")[0] == arg for a in sys.argv) <= 1, "duplicate selector")
    require(
        sum(a.startswith("-i") or a.split("=")[0] == "--inventory" for a in sys.argv) == 1,
        "one inventory required",
    )
    inv, _, _ = selection(env, target, scope, op, args.context)
    offline = args.check or op in OFFLINE
    targets = [target]
    if op == "readiness":
        require(inv.catalog[scope].protection == "replica-of", "no DR pair configured")
        targets = sorted(inv.sites)
    if not offline:
        for t in targets:
            checked_evidence(inv, t, op, scope)
    play = ROOT / "playbooks" / (op + ".yml")
    if not play.exists():
        play = ROOT / "playbooks/operations" / (op + ".yml")
    cmd = [
        "ansible-playbook",
        "-i",
        f"inventories/{env}/hosts.yml",
        str(play),
        "--limit",
        ",".join(targets),
    ]
    cmd += ["--check"] if args.check else []
    cmd += ["--diff"] if args.diff else []
    cmd += ["-" + "v" * min(args.v, 3)] if args.v and offline else []
    safe = {
        k: os.environ[k]
        for k in [
            "HOME",
            "PATH",
            "PYTHONPATH",
            "ANSIBLE_CONFIG",
            "ANSIBLE_HOME",
            "ANSIBLE_COLLECTIONS_PATH",
            "LANG",
        ]
        if k in os.environ
    }
    safe.update(
        REDIS_ENV=env,
        REDIS_TARGET=",".join(targets),
        REDIS_SCOPE=scope,
        REDIS_JOB=op,
        ANSIBLE_NOCOLOR="1",
        ANSIBLE_HOST_PATTERN_MISMATCH="error",
        LC_ALL="C.UTF-8",
    )

    def execute():
        if offline:
            return subprocess.run(cmd, env=safe, cwd=ROOT, timeout=1200).returncode
        safe.update(
            ANSIBLE_STDOUT_CALLBACK="redis_safe",
            ANSIBLE_CALLBACK_PLUGINS=str(ROOT / "callback_plugins"),
        )
        proc = subprocess.run(cmd, env=safe, cwd=ROOT, timeout=1200, capture_output=True, text=True)
        messages = [
            x.removeprefix("REDIS_EVENT ")
            for x in proc.stdout.splitlines()
            if x.startswith("REDIS_EVENT ")
        ]
        for message in messages:
            print(message)
        require(any("changed=" in m for m in messages), "controller stopped without a safe recap")
        return proc.returncode

    if offline:
        return execute()
    with locked(targets, CONTROL / "locks"):
        return execute()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, IndexError, subprocess.TimeoutExpired) as exc:
        # Never stringify an exception raised while parsing authentication material.
        reason = str(exc) if type(exc) is ValueError else "invalid or missing controller inputs"
        sys.exit("Rejected: " + reason)

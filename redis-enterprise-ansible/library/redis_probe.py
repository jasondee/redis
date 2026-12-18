#!/usr/bin/python
"""Application network check. Only emit the stage, never an exception or a key."""

import secrets
import ssl
import time
from pathlib import Path

import redis
from ansible.module_utils.basic import AnsibleModule


def probe(params):
    folder = Path(params["directory"])
    host = params["host"]
    port = params["port"]
    ctx = ssl.create_default_context(cafile=str(folder / "ca.pem"))
    ctx.hostname_checks_common_name = False
    client = folder / "client.pem"
    if client.exists():
        ctx.load_cert_chain(client, folder / "client.key")
    import socket

    with socket.create_connection((host, port), timeout=4) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            expiry = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
            if expiry - time.time() < 7 * 86400:
                raise ValueError("expiry")
    conn = redis.Redis(
        host=host,
        port=port,
        ssl=True,
        ssl_check_hostname=True,
        ssl_cert_reqs="required",
        ssl_ca_certs=str(folder / "ca.pem"),
        ssl_certfile=str(client) if client.exists() else None,
        ssl_keyfile=str(folder / "client.key") if client.exists() else None,
        socket_connect_timeout=4,
        socket_timeout=4,
        username=(folder / "username").read_text().strip(),
        password=(folder / "password").read_text().rstrip("\n"),
        lib_name=None,
        lib_version=None,
    )
    with conn:
        key = params["prefix"] + ":iac:canary"
        if not conn.ping() or conn.get(key) != (folder / "canary").read_bytes():
            raise ValueError("canary")
        if params.get("expected_ttl") is not None:
            measured = conn.ttl(key)
            if measured <= 0 or abs(measured - params["expected_ttl"]) > 2:
                raise ValueError("restored TTL mismatch")
        try:
            conn.get("outside-iac:" + secrets.token_hex(8))
        except redis.exceptions.NoPermissionError:
            pass
        else:
            raise ValueError("missing key restriction")
        if params["write"]:
            key = params["prefix"] + ":iac:" + secrets.token_hex(16)
            value = secrets.token_bytes(16)
            if (
                not conn.set(key, value, nx=True, ex=5)
                or conn.get(key) != value
                or not 0 < conn.ttl(key) <= 5
            ):
                raise ValueError("write")
            time.sleep(5.1)
            if conn.get(key) is not None:
                raise ValueError("expiry")
    return "tls-login-read-deny" + ("-write-expiry" if params["write"] else " (write not tested)")


def main():
    module = AnsibleModule(
        argument_spec=dict(
            host=dict(type="str", required=True),
            port=dict(type="int", required=True),
            directory=dict(type="path", required=True),
            prefix=dict(type="str", required=True),
            write=dict(type="bool", default=False),
        ),
        supports_check_mode=True,
    )
    if module.check_mode:
        module.exit_json(changed=False, coverage="deferred")
    if (
        not 0 < module.params["port"] < 65536
        or not module.params["prefix"].isalnum()
        and not module.params["prefix"].replace("-", "").isalnum()
    ):
        module.fail_json(msg="Invalid probe endpoint or prefix")
    try:
        coverage = probe(module.params)
    except Exception:
        module.fail_json(
            msg="Application probe failed. Check DNS, SAN, trust, expiry, login, canary and ACLs.",
            changed=module.params["write"],
        )
    module.exit_json(changed=module.params["write"], coverage=coverage)


if __name__ == "__main__":
    main()

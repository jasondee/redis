"""TLS loopback only. Implements the discovery, read and SSA subset used by the collection."""

import base64
import copy
import json
import re
import secrets
import shutil
import socketserver
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import yaml

from redis_iac.control import subscription
from redis_iac.model import ROOT, read_inventory
from redis_iac.render import ACL, BIND, DB, LABEL, REC, ROLE, digest, logical, snapshot

OLM = "operators.coreos.com"
APP = "app.redislabs.com"
APIS = {
    "v1": ["Namespace"],
    OLM + "/v1": ["OperatorGroup"],
    OLM + "/v1alpha1": ["InstallPlan", "Subscription", "ClusterServiceVersion"],
    APP + "/v1": [REC],
    APP + "/v1alpha1": [DB, ACL, ROLE, BIND],
}
KINDS = {k.lower() + "s": k for group in APIS.values() for k in group}


class Api(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj, status=200):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        root = self.server.lab
        root.calls.append(("GET", path))
        if self.headers.get("Authorization") != "Bearer " + root.token:
            return self.reply({"message": "unauthorized"}, 401)
        if path == "/version":
            return self.reply(dict(major="1", minor="33", gitVersion="v1.33.0"))
        if path == "/apis":
            groups = []
            for name in (OLM, APP):
                versions = [
                    dict(groupVersion=g, version=g.split("/")[1])
                    for g in APIS
                    if g.startswith(name)
                ]
                groups.append(dict(name=name, versions=versions, preferredVersion=versions[0]))
            return self.reply(dict(kind="APIGroupList", apiVersion="v1", groups=groups))
        version = path.split("/", 2)[-1]
        if version in APIS:
            resources = [
                dict(
                    kind=k,
                    name=k.lower() + "s",
                    namespaced=k != "Namespace",
                    singularName=k.lower(),
                    verbs=["get", "list", "patch", "create"],
                )
                for k in APIS[version]
            ]
            return self.reply(
                dict(
                    apiVersion="v1",
                    kind="APIResourceList",
                    groupVersion=version,
                    resources=resources,
                )
            )
        bits = path.split("/")
        if bits[-1] in KINDS:
            k = KINDS[bits[-1]]
            return self.reply(
                dict(
                    apiVersion=next(g for g in APIS if k in APIS[g]),
                    kind=k + "List",
                    metadata={},
                    items=[x for (kind, n), x in root.objects.items() if k == kind],
                )
            )
        hit = root.objects.get((KINDS.get(bits[-2]), bits[-1]))
        if not hit:
            return self.reply(
                dict(
                    apiVersion="v1",
                    kind="Status",
                    status="Failure",
                    reason="NotFound",
                    code=404,
                    message="missing",
                ),
                404,
            )
        self.reply(hit)

    def do_PATCH(self):
        root = self.server.lab
        obj = yaml.safe_load(self.rfile.read(int(self.headers["content-length"])))
        kind = obj["kind"]
        name = obj["metadata"]["name"]
        root.calls.append((self.command, kind))
        if root.interrupt and kind == ACL:
            return self.reply(
                dict(
                    kind="Status", apiVersion="v1", code=409, reason="Conflict", message=root.token
                ),
                409,
            )
        obj["metadata"].update(generation=1, resourceVersion="2")
        obj["status"] = dict(uid="17", observedGeneration=1)
        if kind == DB:
            obj["status"].update(
                status="active",
                observedShardCount=1,
                internalEndpoints=[dict(host="local", port=obj["spec"]["databasePort"])],
                version="8.2.1",
            )
        root.objects[kind, name] = obj
        self.reply(obj)

    do_POST = do_PATCH


class Client(socketserver.StreamRequestHandler):
    def handle(self):
        stored = {}
        while header := self.rfile.readline():
            args = []
            for i in range(int(header[1:])):
                n = int(self.rfile.readline()[1:])
                args.append(self.rfile.read(n))
                self.rfile.readline()
            cmd = args[0].upper()
            if (
                cmd == b"SET"
                and args[1].startswith(b"reference:iac:")
                and set(args[3:]) == {b"NX", b"EX", b"5"}
            ):
                stored[args[1]] = (args[2], time.monotonic() + 5)
                self.server.lab.probe_writes += 1
                result = b"+OK\r\n"
            elif cmd == b"TTL" and args[1] in stored:
                result = b":4\r\n"
            elif cmd == b"GET" and args[1] in stored:
                value, expires = stored[args[1]]
                result = b"$-1\r\n" if time.monotonic() >= expires else b"$16\r\n" + value + b"\r\n"
            elif cmd == b"GET":
                if args[1].startswith(b"outside-iac:"):
                    result = b"-NOPERM denied\r\n"
                else:
                    result = b"$3\r\nyes\r\n"
            elif cmd == b"PING":
                result = b"+PONG\r\n"
            elif cmd == b"AUTH" and args[-1] == self.server.lab.token.encode():
                result = b"+OK\r\n"
            else:
                result = b"-ERR denied\r\n"
            self.wfile.write(result)


class Lab:
    def __init__(self, tmp):
        self.root = tmp / "project"
        self.token = secrets.token_hex(25)
        self.calls = []
        self.interrupt = True
        self.probe_writes = 0
        self.objects = {}
        shutil.copytree(
            ROOT,
            self.root,
            ignore=shutil.ignore_patterns(".ansible", "__pycache__", ".pytest_cache", ".git"),
        )
        self.base = tmp / "control"
        self.folder = self.base / "qa_dc1"
        self.folder.mkdir(parents=True)
        (self.base / "locks").mkdir()
        cert = tmp / "cert.pem"
        key = tmp / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-keyout",
                key,
                "-out",
                cert,
                "-days",
                "30",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            check=True,
            capture_output=True,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), Api)
        self.client = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Client)
        for server in (self.api, self.client):
            server.lab = self
            server.socket = context.wrap_socket(server.socket, server_side=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        source = self.root / "redis_iac/control.py"
        # Only the private temporary copy trusts the test user's loopback mount.
        code = source.read_text().replace("/etc/redis-iac", str(self.base))
        code = re.sub(r"st_uid\s*==\s*0", f"st_uid == {tmp.stat().st_uid}", code)
        code, n = re.subn(
            r'host=d.name\s*\+\s*"\."\s*\+\s*site.domain,\s*port=d.port',
            'host="127.0.0.1",port=' + str(self.client.server_address[1]),
            code,
        )
        assert n == 1
        source.write_text(code)
        source = self.root / "roles/redis_verify/defaults/main.yml"
        source.write_text("---\nredis_verify_delay: 0\nredis_verify_retries: 1\n")
        invroot = self.root / "inventories/qa"
        for file in invroot.rglob("*.yml"):
            text = (
                file.read_text()
                .replace("disconnected: true", "disconnected: false")
                .replace("fictional-", "test-")
                .replace("sample-", "test-")
                .replace(".invalid", ".test")
            )
            text = text.replace("api.qa-dc1.test:6443", "127.0.0.1:" + str(self.api.server_port))
            file.write_text(text)
        self.inv = read_inventory(invroot, "qa")
        state = snapshot(self.inv)
        (self.root / "reviewed/qa.yml").write_text(yaml.safe_dump(state))
        self.site = site = self.inv.sites["qa_dc1"]
        config = dict(
            apiVersion="v1",
            kind="Config",
            clusters=[
                dict(
                    name="local",
                    cluster={
                        "server": site.server,
                        "certificate-authority-data": base64.b64encode(cert.read_bytes()).decode(),
                    },
                )
            ],
            contexts=[
                dict(
                    name=site.context,
                    context=dict(namespace=site.namespace, cluster="local", user="test"),
                )
            ],
            users=[dict(name="test", user=dict(token=self.token))],
        )
        config["current-context"] = site.context
        (self.folder / "kubeconfig").write_text(json.dumps(config))
        app = self.folder / "reference"
        app.mkdir()
        for file, value in [
            ("username", "test"),
            ("password", self.token),
            ("canary", "yes"),
            ("ca.pem", cert.read_text()),
        ]:
            (app / file).write_text(value)
        self.olm = dict(
            csv="test-csv",
            subscription="test-sub",
            package="test-operator",
            source="test-source",
            source_namespace="test-source",
            channel="test",
        )

        def add(kind, name, **kwargs):
            self.objects[kind, name] = dict(
                apiVersion=next(g for g in APIS if kind in APIS[g]),
                kind=kind,
                metadata=dict(name=name),
                **kwargs,
            )

        for ns, uid in [("kube-system", site.cluster_uid), (site.namespace, site.namespace_uid)]:
            add("Namespace", ns)
            self.objects["Namespace", ns]["metadata"].update(
                uid=uid, labels={LABEL + "site": site.context}
            )
        add("OperatorGroup", "local", spec=dict(targetNamespaces=[site.namespace]))
        add(
            "Subscription",
            "test-sub",
            spec=subscription(dict(site=site.model_dump(), olm=self.olm))["spec"],
            status=dict(installedCSV="test-csv"),
        )
        add("ClusterServiceVersion", "test-csv", status=dict(phase="Succeeded"))
        for obj in state["qa_dc1"]["objects"]:
            if logical(obj) != "reference":
                self.objects[obj["kind"], obj["metadata"]["name"]] = copy.deepcopy(obj) | dict(
                    status=dict(state="Running")
                )

    def run(self, op="deploy", success=True, extra=()):
        checks = "permission catalog_certified operator_group unprivileged_scc image_pull traffic quota storage_rwo eligible_zones rack_rbac crd_match webhooks csv_images service_account secret_keys trust monitoring quorum placement shard_separation survivor_capacity license identities app_network backup_encryption probe_authorized"
        nodes = [
            dict(
                worker=str(i),
                zone=str(i),
                free_mb=12000,
                disk_mb=60000,
                slots=4,
                ready=True,
                copies=[dict(mb=512, disk_mb=2560, peer_zone=str((i + 1) % 3))],
            )
            for i in range(3)
        ]
        report = dict(
            nodes=nodes,
            approved_creates=[k + "/reference-cache" for k in [DB, ACL, ROLE, BIND]],
            target="qa_dc1",
            database="reference",
            intent=digest(self.inv.model_dump()),
            action=op,
            observed=time.time(),
            expires=time.time() + 500,
            checks=dict.fromkeys(checks.split(), True),
            cluster_uid=self.site.cluster_uid,
            namespace_uid=self.site.namespace_uid,
            openshift="4.20",
            operator="8.2.6-24",
            topology=dict(reference=dict(writers=["qa_dc1"], transition=False)),
            olm=self.olm,
        )
        (self.folder / f"approval-{op}.json").write_text(json.dumps(report))
        self.calls.clear()
        result = subprocess.run(
            [
                "bash",
                "run",
                op,
                "-i",
                "qa",
                "--limit",
                "qa_dc1",
                "--context",
                "qa-dc1",
                "--db",
                "reference",
                *extra,
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=180,
        )
        out = result.stdout + result.stderr
        if self.token in out:
            raise AssertionError("test credential leaked")
        if (result.returncode == 0) != success:
            raise AssertionError(out[-2600:] + str(self.calls[-10:]))
        return out, [k for m, k in self.calls if m != "GET"]

    def close(self):
        for s in self.api, self.client:
            s.shutdown()
            s.server_close()

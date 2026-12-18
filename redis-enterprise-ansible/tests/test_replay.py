from mock_api import Lab

from redis_iac.control import locked
from redis_iac.render import ACL, BIND, DB, ROLE


def test_replay(tmp_path):
    lab = Lab(tmp_path)
    try:
        with locked(["qa_dc1"], lab.base / "locks"):
            out, writes = lab.run(success=False)
            assert "busy target" in out and not lab.calls
        out, writes = lab.run("probe", extra=("--check", "--diff", "-vvv"))
        assert not lab.calls and lab.probe_writes == 0
        out, writes = lab.run(success=False, extra=("-vvv", "--diff"))
        assert writes == [DB, ACL], out[-1500:] + str(lab.calls)
        lab.interrupt = False
        out, writes = lab.run()
        assert writes == [ACL, ROLE, BIND] and "changed=3 " in out
        out, writes = lab.run(extra=("-vvv",))
        assert writes == [] and "changed=0 " in out and "write not tested" in out
        assert lab.probe_writes == 0
        out, writes = lab.run("probe")
        assert "write-expiry" in out and lab.probe_writes == 1 and writes == []
        db = lab.objects[DB, "reference-cache"]
        db["spec"]["proxyPolicy"] = "all-master-shards"
        db["spec"]["tlsMode"] = "disabled"
        out, writes = lab.run("drift")
        assert "spec.tlsMode" in out and "proxyPolicy" not in out and not writes
        out, writes = lab.run("deploy", False)
        assert "protection" in out and not writes
        db["spec"]["tlsMode"] = "enabled"
        db["status"]["observedGeneration"] = 0
        out, writes = lab.run("verify", False)
        assert "stale generation" in out and not writes
        db["status"].update(observedGeneration=1, specStatus="Invalid")
        out, writes = lab.run("verify", False)
        assert "terminal" in out and not writes
        db["status"].pop("specStatus")
        lab.client.shutdown()
        lab.client.server_close()
        out, writes = lab.run("verify", False)
        assert "Application probe failed" in out and not writes
    finally:
        lab.close()

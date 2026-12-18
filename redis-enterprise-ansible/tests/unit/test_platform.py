import pytest

from redis_iac.model import ROOT, read_inventory
from redis_iac.platform import platform_checks
from redis_iac.render import LABEL, ZONE


def test_platform():
    inv = read_inventory(ROOT / "inventories/qa", "qa")
    policy = inv.policy.model_dump()
    site = inv.sites["qa_dc1"].model_dump()
    workers = [
        dict(
            metadata=dict(name=str(i), labels={LABEL + "pool": "redis", ZONE: str(i)}),
            spec={},
            status=dict(
                conditions=[dict(type="Ready", status="True")],
                allocatable=dict(cpu="4500m", memory="24Gi"),
            ),
        )
        for i in range(3)
    ]
    rows = [
        [
            dict(
                status=dict(
                    desired=dict(version="4.20.2"),
                    conditions=[dict(type="Available", status="True")],
                )
            )
        ],
        [dict(provisioner="test", metadata=dict(name=site["storage_class"]))],
        workers,
        [],
        [dict(metadata=dict(name=site["service_account"]))],
        [
            dict(
                allowPrivilegedContainer=False,
                allowPrivilegeEscalation=False,
                requiredDropCapabilities=["ALL"],
            )
        ],
    ]
    platform_checks(site, policy, rows)
    workers[0]["spec"]["unschedulable"] = True
    with pytest.raises(ValueError, match="workers"):
        platform_checks(site, policy, rows)
    workers[0]["spec"].clear()
    rows[3].append(dict(status=dict(hard={"requests.memory": "32Gi"})))
    with pytest.raises(ValueError, match="quota"):
        platform_checks(site, policy, rows)

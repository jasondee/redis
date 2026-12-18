import time

from redis_iac.control import discovery, health, intent, public_plan
from redis_iac.operations import recovery_status
from redis_iac.render import logical


class FilterModule:
    def filters(self):
        return dict(
            redis_intent=intent,
            redis_discovery=discovery,
            redis_public=public_plan,
            redis_health=health,
            redis_recovery=recovery_status,
            redis_id=logical,
            redis_fresh=lambda t: time.time() < t,
        )

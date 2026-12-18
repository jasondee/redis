"""Ansible can print API exception text even for a censored result. Allowlist events."""

import json

from ansible.plugins.callback import CallbackBase


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "stdout"
    CALLBACK_NAME = "redis_safe"

    def emit(self, value):
        self._display.display("REDIS_EVENT " + json.dumps(value, default=str))

    def v2_runner_on_ok(self, result):
        data = result._result
        if result._task.action.split(".")[-1] == "debug":
            self.emit(data.get("msg", data.get("redis_intent_run.summary", {})))

    def v2_runner_on_failed(self, result, ignore_errors=False):
        task = result._task
        message = "Inspect scoped access, prerequisites and operator events."
        if task.action.split(".")[-1] == "fail":
            message = result._result.get("msg", "stopped")
        if task.action.split(".")[-1] == "redis_probe":
            message = "Application probe failed. Check DNS, SAN, trust, login, canary and ACL."
        self.emit([result._host.get_name(), task.get_name(), message])

    def v2_playbook_on_stats(self, stats):
        for host in sorted(stats.processed):
            counts = stats.summarize(host)
            self.emit(host + " " + " ".join(f"{k}={v}" for k, v in counts.items()))

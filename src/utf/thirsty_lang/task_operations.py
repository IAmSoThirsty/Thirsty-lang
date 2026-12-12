"""Portable operations on active DNS and HTTPS tasks."""

from utf.thirsty_lang import async_dns, async_https
from utf.thirsty_lang.execution import active_tasks

MODULE = "thirst::tasks"
READY_OP = "task-ready"

HostTask = async_dns.DnsTask | async_https.HttpsTask


def _require_task(value: object) -> HostTask:
    if type(value) is not async_dns.DnsTask and type(value) is not async_https.HttpsTask:
        raise TypeError("Expected a Task")
    if value._scope is not active_tasks():
        raise ValueError("Task is not active in this run")
    return value


def join(value: object) -> tuple[str, ...] | async_https.Response:
    return _require_task(value)._redeem()


def ready(value: object) -> bool:
    return _require_task(value)._ready()


def cancel(value: object) -> bool:
    task = _require_task(value)
    kind = async_dns.KIND if type(task) is async_dns.DnsTask else async_https.KIND
    return task._scope.cancel(kind, task._ticket)


def exports() -> dict:
    return {"join": join, "ready": ready, "cancel": cancel}

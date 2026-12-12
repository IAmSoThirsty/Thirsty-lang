"""Portable operations on active DNS and HTTPS tasks."""

from collections.abc import Callable
from typing import TypeVar

from utf.thirsty_lang import async_dns, async_https
from utf.thirsty_lang.execution import active_tasks, checkpoint_execution
from utf.thirsty_lang.task_scope import MAX_PENDING_TASKS, TaskScope, checked_wait_ms

MODULE = "thirst::tasks"
READY_OP = "task-ready"
WAIT_ANY_OP = "tasks-wait-any"
WAIT_ALL_OP = "tasks-wait-all"
WAIT_OPS = frozenset({WAIT_ANY_OP, WAIT_ALL_OP})
WaitResult = TypeVar("WaitResult", int, bool)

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


def _kind(task: HostTask) -> object:
    return async_dns.KIND if type(task) is async_dns.DnsTask else async_https.KIND


def cancel(value: object) -> bool:
    task = _require_task(value)
    return task._scope.cancel(_kind(task), task._ticket)


def wait_any(timeout_ms: int, first: object, *others: object) -> int:
    return _wait(TaskScope.wait_any, timeout_ms, first, *others)


def wait_all(timeout_ms: int, first: object, *others: object) -> bool:
    return _wait(TaskScope.wait_all, timeout_ms, first, *others)


def _wait(
    observe: Callable[
        [TaskScope, tuple[tuple[object, str], ...], int, Callable[[], None], Callable[[], None]],
        WaitResult,
    ],
    timeout_ms: int,
    first: object,
    *others: object,
) -> WaitResult:
    timeout_ms = checked_wait_ms(timeout_ms)
    if len(others) >= MAX_PENDING_TASKS:
        raise ValueError(f"Expected one to {MAX_PENDING_TASKS} Tasks")
    tasks = tuple(_require_task(value) for value in (first, *others))
    handles = tuple((_kind(task), task._ticket) for task in tasks)

    def authorize_observation() -> None:
        checks = tuple(task._observe() for task in tasks)
        for check in checks:
            check.check_live()
        # A trusted callback for any member can change an earlier binding.
        for check in checks:
            check.check_bindings()

    return observe(tasks[0]._scope, handles, timeout_ms, checkpoint_execution, authorize_observation)


def exports() -> dict:
    return {
        "join": join, "ready": ready, "cancel": cancel,
        "wait_any": wait_any, "wait_all": wait_all,
    }

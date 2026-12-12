"""Governed asynchronous system DNS with run-owned opaque task handles."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from utf.thirsty_lang import dns_tools
from utf.thirsty_lang.execution import (
    active_tasks,
    charge_network,
    checkpoint_execution,
)
from utf.thirsty_lang.task_scope import (
    TaskAuthorization,
    TaskBinder,
    TaskKind,
    TaskScope,
    bind_task_access,
)
from utf.thirsty_lang.typesys import (
    AnyType,
    PositionalTupleType,
    StringType,
    TaskType,
    TupleType,
)

MODULE = "thirst::async_dns"
TASK_TAG = "AsyncDnsTask@stdlib"
KIND = TaskKind[tuple[str, ...]]()
BEGIN_OP = "async-dns-begin"
JOIN_OP = "async-dns-join"
CANCEL_OP = "async-dns-cancel"
OPS = (BEGIN_OP, JOIN_OP, CANCEL_OP)


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class DnsTask:
    _scope: TaskScope
    _ticket: str
    _redeem: Callable[[], tuple[str, ...]]
    _ready: Callable[[], bool]
    _observe: Callable[[], TaskAuthorization]

    def __repr__(self) -> str:
        return "Task()"


def supports_task_type(descriptor: TaskType) -> bool:
    result = descriptor.type_args[0]
    return isinstance(result, AnyType) or (
        isinstance(result, TupleType)
        and not isinstance(result, PositionalTupleType)
        and isinstance(result.item_type, (StringType, AnyType))
    )


def _resolve(
    name: str, timeout: int, checkpoint: Callable[[], None]
) -> tuple[str, ...]:
    return tuple(dns_tools.lookup(name, timeout, checkpoint=checkpoint))


def start(
    scope: TaskScope,
    name: str,
    timeout: int,
    *,
    subject: str | None = None,
) -> str:
    """Start work after the host has admitted the absolute DNS target."""
    return scope.start(
        KIND,
        dns_tools.TARGET_PREFIX + name,
        partial(_resolve, name, timeout),
        subject=subject,
    )


def begin(
    host: str,
    timeout_ms: int = dns_tools.DEFAULT_TIMEOUT_MS,
    *,
    authorize: Callable[[str], None],
    bind: TaskBinder,
    authorize_observation: Callable[[str], TaskAuthorization] | None = None,
) -> DnsTask:
    name = dns_tools.canonical_name(host)
    timeout = dns_tools.checked_timeout(timeout_ms)
    target = dns_tools.TARGET_PREFIX + name
    authorize(target)
    scope = active_tasks()
    charge_network(operations=1)
    ticket = start(scope, name, timeout)

    redeem, ready, observe = bind_task_access(
        scope, KIND, ticket, target, authorize, bind, checkpoint_execution,
        authorize_observation,
        charge_delivery=lambda addresses: charge_network(input_bytes=sum(len(address) for address in addresses)),
    )
    return DnsTask(scope, ticket, redeem, ready, observe)


def _require_task(value: object) -> DnsTask:
    if type(value) is not DnsTask:
        raise TypeError("Expected an asynchronous DNS Task")
    if value._scope is not active_tasks():
        raise ValueError("Task is not active in this run")
    return value


def join(value: object) -> tuple[str, ...]:
    return _require_task(value)._redeem()


def cancel(value: object) -> bool:
    task = _require_task(value)
    return task._scope.cancel(KIND, task._ticket)


def exports() -> dict:
    return {"begin": begin, "join": join, "cancel": cancel}

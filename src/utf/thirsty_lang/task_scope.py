"""Ownership and cooperative cancellation for bounded native-worker tasks."""

from collections.abc import Callable
from concurrent.futures import (
    ALL_COMPLETED,
    FIRST_COMPLETED,
    Future,
    ThreadPoolExecutor,
    wait,
)
from contextvars import Context
from dataclasses import dataclass
from functools import partial
from secrets import token_hex
from threading import Event
from time import monotonic
from typing import Generic, Protocol, TypeVar, cast

MAX_PENDING_TASKS = 4
MAX_WAIT_MS = 15_000
T = TypeVar("T")


def checked_wait_ms(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_WAIT_MS:
        raise ValueError(f"Task wait timeout must be an Int from 0 to {MAX_WAIT_MS} milliseconds")
    return value


class TaskBinder(Protocol):
    """Retain the creator's restrictions with a result-preserving callback."""

    def __call__(self, callback: Callable[[], T], /) -> Callable[[], T]: ...


@dataclass(frozen=True, slots=True)
class TaskAuthorization:
    """Checks retained from a successful task observation authorization."""

    check_live: Callable[[], None]
    check_bindings: Callable[[], None]


class TaskCancelled(RuntimeError):
    """Stop work in an adapter worker and let that worker reap its resources."""


class TaskKind(Generic[T]):
    """Distinguish adapters even when their workers return the same Python type."""


@dataclass(frozen=True, slots=True)
class _Pending:
    kind: object
    target: str
    subject: str | None
    future: Future[object]
    stopped: Event


class TaskScope:
    """Own tasks from a single run. Only the owner calls registry methods."""

    def __init__(self, check_owner: Callable[[], None]):
        self._check_owner = check_owner
        self._pending: dict[str, _Pending] = {}
        self._workers = ThreadPoolExecutor(max_workers=MAX_PENDING_TASKS)
        self._closed = False

    def start(
        self,
        kind: TaskKind[T],
        target: str,
        work: Callable[[Callable[[], None]], T],
        *,
        subject: str | None = None,
    ) -> str:
        if self._closed:
            raise ValueError("Task scope is closed")
        if len(self._pending) >= MAX_PENDING_TASKS:
            raise ValueError("Pending task limit exceeded")
        self._check_owner()
        ticket = token_hex(16)
        while ticket in self._pending:
            ticket = token_hex(16)
        stopped = Event()

        def checkpoint() -> None:
            if stopped.is_set():
                raise TaskCancelled("Task cancelled")
            self._check_owner()

        def run() -> object:
            checkpoint()
            return work(checkpoint)

        future = self._workers.submit(Context().run, run)
        self._pending[ticket] = _Pending(kind, target, subject, future, stopped)
        return ticket

    def _get(self, kind: object, ticket: object, subject: str | None) -> _Pending:
        task = (
            self._pending.get(ticket)
            if type(ticket) is str and len(ticket) == 32
            else None
        )
        if task is None or task.kind is not kind or task.subject != subject:
            raise ValueError("Task is not active in this run")
        return task

    def target(self, kind: object, ticket: object, *, subject: str | None = None) -> str:
        return self._get(kind, ticket, subject).target

    def ready(self, kind: object, ticket: str, *, subject: str | None = None) -> bool:
        """Observe completion without reading or consuming the worker result."""
        return self._get(kind, ticket, subject).future.done()

    def wait_any(
        self,
        handles: tuple[tuple[object, str], ...],
        timeout_ms: int,
        checkpoint: Callable[[], None],
        authorize_observation: Callable[[], None],
        *,
        subject: str | None = None,
    ) -> int:
        """Return the first completed position, or -1 when the wait expires."""
        completed = self._wait_group(
            handles, timeout_ms, checkpoint, authorize_observation, subject=subject,
            all_tasks=False,
        )
        return next(iter(completed), -1)

    def wait_all(
        self,
        handles: tuple[tuple[object, str], ...],
        timeout_ms: int,
        checkpoint: Callable[[], None],
        authorize_observation: Callable[[], None],
        *,
        subject: str | None = None,
    ) -> bool:
        """Return whether every task completed within one wait, retaining all handles."""
        completed = self._wait_group(
            handles, timeout_ms, checkpoint, authorize_observation, subject=subject,
            all_tasks=True,
        )
        return len(completed) == len(handles)

    def _wait_group(
        self,
        handles: tuple[tuple[object, str], ...],
        timeout_ms: int,
        checkpoint: Callable[[], None],
        authorize_observation: Callable[[], None],
        *,
        subject: str | None,
        all_tasks: bool,
    ) -> tuple[int, ...]:
        timeout_ms = checked_wait_ms(timeout_ms)
        if not 1 <= len(handles) <= MAX_PENDING_TASKS:
            raise ValueError(f"Expected one to {MAX_PENDING_TASKS} Tasks")
        if len({ticket for _, ticket in handles}) != len(handles):
            raise ValueError("Task wait requires distinct handles")
        futures = tuple(
            self._get(kind, ticket, subject).future for kind, ticket in handles
        )
        def authorize_group() -> None:
            authorize_observation()
            checkpoint()
            # A trusted authorization callback can retire an earlier member.
            for (kind, ticket), future in zip(handles, futures, strict=True):
                if self._get(kind, ticket, subject).future is not future:
                    raise ValueError("Task is not active in this run")

        checkpoint()
        authorize_group()
        end = monotonic() + timeout_ms / 1000
        required = len(futures) if all_tasks else 1
        return_when = ALL_COMPLETED if all_tasks else FIRST_COMPLETED
        done = {future for future in futures if future.done()}
        remaining = end - monotonic()
        while len(done) < required and remaining > 0:
            # Keep the native completion snapshot even if our thread resumes after the deadline.
            done, _ = wait(futures, timeout=min(0.05, remaining), return_when=return_when)
            checkpoint()
            remaining = end - monotonic()
        authorize_group()
        return tuple(i for i, future in enumerate(futures) if future in done)

    def join(
        self,
        kind: TaskKind[T],
        ticket: str,
        checkpoint: Callable[[], None],
        *,
        subject: str | None = None,
        authorize_delivery: Callable[[], None] | None = None,
    ) -> T:
        task = self._get(kind, ticket, subject)
        try:
            while not task.future.done():
                checkpoint()
                wait((task.future,), timeout=0.05)
            checkpoint()
            if authorize_delivery is not None:
                authorize_delivery()
                checkpoint()
            # Ticket ownership and kind were checked before accessing the worker.
            return cast(T, task.future.result())
        finally:
            self._retire(ticket, task)

    def cancel(self, kind: object, ticket: str, *, subject: str | None = None) -> bool:
        self._retire(ticket, self._get(kind, ticket, subject))
        return True

    def _retire(self, ticket: str, task: _Pending) -> None:
        task.stopped.set()
        if not task.future.cancel():
            wait((task.future,))
        del self._pending[ticket]

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in self._pending.values():
            task.stopped.set()
        self._workers.shutdown(wait=True, cancel_futures=True)
        self._pending.clear()



def bind_task_access(
    scope: TaskScope,
    kind: TaskKind[T],
    ticket: str,
    target: str,
    authorize: Callable[[str], None],
    bind: TaskBinder,
    checkpoint: Callable[[], None],
    authorize_observation: Callable[[str], TaskAuthorization] | None = None,
    charge_delivery: Callable[[T], None] | None = None,
) -> tuple[Callable[[], T], Callable[[], bool], Callable[[], TaskAuthorization]]:
    """Apply creator and live consumer restrictions to task observations."""

    def check_access() -> None:
        scope.target(kind, ticket)
        authorize(target)

    def redeem() -> T:
        check_access()
        result = scope.join(
            kind, ticket, checkpoint, authorize_delivery=partial(authorize, target),
        )
        if charge_delivery is not None:
            charge_delivery(result)
        return result

    def ready() -> bool:
        check_access()
        checkpoint()
        return scope.ready(kind, ticket)

    def observe() -> TaskAuthorization:
        scope.target(kind, ticket)
        if authorize_observation is None:
            raise ValueError("Task wait requires live authorization checks")
        return authorize_observation(target)

    return bind(redeem), bind(ready), bind(observe)

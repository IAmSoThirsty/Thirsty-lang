"""Ownership and cooperative cancellation for bounded native-worker tasks."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextvars import Context
from dataclasses import dataclass
from secrets import token_hex
from threading import Event
from typing import Generic, TypeVar

MAX_PENDING_TASKS = 4
T = TypeVar("T")


class TaskCancelled(RuntimeError):
    """Stop work in an adapter worker and let that worker reap its resources."""


@dataclass(frozen=True, slots=True)
class _Pending(Generic[T]):
    target: str
    subject: str | None
    future: Future[T]
    stopped: Event


class TaskScope(Generic[T]):
    """Own tasks from a single run. Only the owner calls registry methods."""

    def __init__(self, check_owner: Callable[[], None]):
        self._check_owner = check_owner
        self._pending: dict[str, _Pending[T]] = {}
        self._workers = ThreadPoolExecutor(max_workers=MAX_PENDING_TASKS)
        self._closed = False

    def start(
        self,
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

        def run() -> T:
            checkpoint()
            return work(checkpoint)

        future = self._workers.submit(Context().run, run)
        self._pending[ticket] = _Pending(target, subject, future, stopped)
        return ticket

    def _get(self, ticket: object, subject: str | None) -> _Pending[T]:
        task = (
            self._pending.get(ticket)
            if type(ticket) is str and len(ticket) == 32
            else None
        )
        if task is None or task.subject != subject:
            raise ValueError("Task is not active in this run")
        return task

    def target(self, ticket: object, *, subject: str | None = None) -> str:
        return self._get(ticket, subject).target

    def join(
        self,
        ticket: str,
        checkpoint: Callable[[], None],
        *,
        subject: str | None = None,
    ) -> T:
        task = self._get(ticket, subject)
        try:
            while not task.future.done():
                checkpoint()
                wait((task.future,), timeout=0.05)
            checkpoint()
            return task.future.result()
        finally:
            self._retire(ticket, task)

    def cancel(self, ticket: str, *, subject: str | None = None) -> bool:
        self._retire(ticket, self._get(ticket, subject))
        return True

    def _retire(self, ticket: str, task: _Pending[T]) -> None:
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

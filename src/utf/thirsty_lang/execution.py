"""Shared execution defaults; source semantics cannot grant host authority."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from math import isfinite
from threading import RLock, get_ident
from time import monotonic

from utf.thirsty_lang.https_stream import HttpsStreamScope
from utf.thirsty_lang.network_budget import (
    DEFAULT_MAX_NETWORK_INPUT_BYTES,
    DEFAULT_MAX_NETWORK_OPERATIONS,
    NetworkBudget,
    NetworkBudgetExceeded,
)
from utf.thirsty_lang.sequences import MAX_SEQUENCE_RESULT_UNITS
from utf.thirsty_lang.source_limits import SourceImportBudget, SourceImportLimitError
from utf.thirsty_lang.task_scope import TaskCancelled, TaskScope


class ExecutionError(RuntimeError):
    """Host execution control failure, outside guest exception handling."""


FILE_INPUT_LIMIT_ERROR = "file input byte limit exceeded"
FILE_OUTPUT_LIMIT_ERROR = "file output byte limit exceeded"
INTEGER_BIT_LIMIT_ERROR = "integer arithmetic bit limit exceeded"
TOTAL_COMPREHENSION_LIMIT_ERROR = "total comprehension entry limit exceeded"
TOTAL_SEQUENCE_LIMIT_ERROR = "total sequence result limit exceeded"
DEFAULT_MAX_TOTAL_SEQUENCE_UNITS = 16_777_216
DEFAULT_MAX_INTEGER_BITS = 65_536
MAX_INTEGER_BITS = 1_000_000
INTEGER_BITS_ENV = "THIRSTY_JS_MAX_INTEGER_BITS"


class ExecutionBusyError(ExecutionError):
    """A different execution already owns the requested interpreter state."""


class ExecutionClosedError(ExecutionError):
    """The interpreter's shared execution lifetime has ended."""


class ExecutionStopped(ExecutionError):
    """A cooperative limit or cancellation has terminated a logical run."""

    def __init__(self, reason: str, steps: int):
        self.reason = reason
        self.steps = steps
        super().__init__(f"execution stopped: {reason} (steps={steps})")


@dataclass(frozen=True)
class ExecutionLimits:
    """Finite host limits shared across a complete logical execution.

    Steps count AST dispatches and callable entry. Time is checked cooperatively;
    neither a step nor a deadline preempts a blocking foreign operation.
    """

    max_steps: int = 1_000_000
    timeout_seconds: float = 30.0
    max_call_depth: int = 64
    max_stdout_bytes: int = 1_048_576
    max_stdin_bytes: int = 1_048_576
    max_comprehension_entries: int = MAX_SEQUENCE_RESULT_UNITS
    max_file_output_bytes: int = 16_777_216
    max_file_input_bytes: int = 16_777_216
    max_network_operations: int = DEFAULT_MAX_NETWORK_OPERATIONS
    max_network_input_bytes: int = DEFAULT_MAX_NETWORK_INPUT_BYTES
    max_integer_bits: int = DEFAULT_MAX_INTEGER_BITS
    max_total_comprehension_entries: int = MAX_SEQUENCE_RESULT_UNITS
    max_total_sequence_units: int = DEFAULT_MAX_TOTAL_SEQUENCE_UNITS

    def __post_init__(self):
        for name in ("max_steps", "max_call_depth"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive Int")
        for name in (
            "max_stdout_bytes",
            "max_stdin_bytes",
            "max_file_input_bytes",
            "max_file_output_bytes",
            "max_network_operations",
            "max_network_input_bytes",
            "max_total_comprehension_entries",
            "max_total_sequence_units",
        ):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value < 2**63:
                raise ValueError(f"{name} must be a nonnegative signed 64-bit Int")
        count = self.max_comprehension_entries
        if type(count) is not int or not 0 <= count <= MAX_SEQUENCE_RESULT_UNITS:
            raise ValueError(
                f"max_comprehension_entries must be an Int from 0 to {MAX_SEQUENCE_RESULT_UNITS}"
            )
        count = self.max_integer_bits
        if type(count) is not int or not 0 <= count <= MAX_INTEGER_BITS:
            raise ValueError(f"max_integer_bits must be an Int from 0 to {MAX_INTEGER_BITS}")
        value = self.timeout_seconds
        try:
            valid_time = type(value) in (int, float) and value > 0 and isfinite(value)
        except OverflowError:
            valid_time = False
        if not valid_time:
            raise ValueError("timeout_seconds must be positive and finite")


_STATE_LOCK = RLock()
_CURRENT_RUN: ContextVar["_ExecutionRun | None"] = ContextVar(
    "thirsty_execution_run", default=None
)


class _ExecutionRun:
    def __init__(self):
        self.started = monotonic()
        self.diagnostic_token = object()
        self.steps = 0
        self.call_depth = 0
        self.stdout_bytes = 0
        self.stdin_bytes = 0
        self.file_input_bytes = 0
        self.file_output_bytes = 0
        self.source_imports = SourceImportBudget()
        self.max_comprehension_entries = MAX_SEQUENCE_RESULT_UNITS
        self.max_total_comprehension_entries: int | None = None
        self.comprehension_entries = 0
        self.sequence_units = 0
        self.max_total_sequence_units: int | None = None
        self.max_integer_bits = MAX_INTEGER_BITS
        self.max_steps: int | None = None
        self.max_call_depth: int | None = None
        self.max_stdout_bytes: int | None = None
        self.max_stdin_bytes: int | None = None
        self.max_file_input_bytes: int | None = None
        self.max_file_output_bytes: int | None = None
        self.deadline: float | None = None
        self.reason: str | None = None
        self.thread_id: int | None = get_ident()
        self.worker = False
        self.finished = False
        self.domains: list[ExecutionDomain] = []
        self.tasks: TaskScope | None = None
        self.https_streams: HttpsStreamScope | None = None
        self.network_budget: NetworkBudget | None = None

    def check_background(self) -> None:
        """Let a native worker observe cancellation without entering guest execution."""
        with _STATE_LOCK:
            if self.finished or self.reason is not None or (
                self.deadline is not None and monotonic() >= self.deadline
            ):
                raise TaskCancelled("Task cancelled by execution stop")

    def check(self, *, step=False):
        # The lock serializes cancellation and ownership checks, not guest code.
        with _STATE_LOCK:
            if self.finished:
                raise ExecutionClosedError("execution context has already finished")
            if self.thread_id != get_ident():
                raise ExecutionBusyError("execution is active on another thread")
            if self.reason is None and self.deadline is not None:
                if monotonic() >= self.deadline:
                    self.reason = "deadline exceeded"
            if self.reason is None and step:
                if self.max_steps is not None and self.steps >= self.max_steps:
                    self.reason = "step limit exceeded"
                else:
                    self.steps += 1
            if self.reason is not None:
                raise ExecutionStopped(self.reason, self.steps)

    def join(self, domain: "ExecutionDomain"):
        with _STATE_LOCK:
            self.check()
            if domain._closed:
                raise ExecutionClosedError("interpreter execution is closed")
            if domain._active is not None and domain._active is not self:
                raise ExecutionBusyError("interpreter has another active execution")
            if domain not in self.domains:
                limits = domain.limits
                domain._active = self
                self.domains.append(domain)
                self.max_steps = min(
                    self.max_steps or limits.max_steps, limits.max_steps
                )
                self.max_call_depth = min(
                    self.max_call_depth or limits.max_call_depth, limits.max_call_depth
                )
                stdout_limit = limits.max_stdout_bytes
                if self.max_stdout_bytes is not None:
                    stdout_limit = min(self.max_stdout_bytes, stdout_limit)
                self.max_stdout_bytes = stdout_limit
                stdin_limit = limits.max_stdin_bytes
                if self.max_stdin_bytes is not None:
                    stdin_limit = min(self.max_stdin_bytes, stdin_limit)
                self.max_stdin_bytes = stdin_limit
                file_input_limit = limits.max_file_input_bytes
                if self.max_file_input_bytes is not None:
                    file_input_limit = min(self.max_file_input_bytes, file_input_limit)
                self.max_file_input_bytes = file_input_limit
                file_output_limit = limits.max_file_output_bytes
                if self.max_file_output_bytes is not None:
                    file_output_limit = min(
                        self.max_file_output_bytes, file_output_limit
                    )
                self.max_file_output_bytes = file_output_limit
                self.max_comprehension_entries = min(
                    self.max_comprehension_entries, limits.max_comprehension_entries
                )
                total_limit = limits.max_total_comprehension_entries
                if self.max_total_comprehension_entries is not None:
                    total_limit = min(total_limit, self.max_total_comprehension_entries)
                self.max_total_comprehension_entries = total_limit
                sequence_limit = limits.max_total_sequence_units
                if self.max_total_sequence_units is not None:
                    sequence_limit = min(sequence_limit, self.max_total_sequence_units)
                self.max_total_sequence_units = sequence_limit
                self.max_integer_bits = min(self.max_integer_bits, limits.max_integer_bits)
                if self.network_budget is None:
                    self.network_budget = NetworkBudget(
                        limits.max_network_operations, limits.max_network_input_bytes,
                    )
                else:
                    try:
                        self.network_budget.restrict(
                            limits.max_network_operations, limits.max_network_input_bytes,
                        )
                    except NetworkBudgetExceeded as error:
                        self.stop(str(error))
                deadline = self.started + limits.timeout_seconds
                self.deadline = min(self.deadline or deadline, deadline)
            # A tighter definer limit accounts for work already done by callers.
            if self.reason is None:
                if self.max_steps is not None and self.steps > self.max_steps:
                    self.reason = "step limit exceeded"
                elif (
                    self.max_call_depth is not None
                    and self.call_depth > self.max_call_depth
                ):
                    self.reason = "call depth limit exceeded"
                elif (
                    self.max_stdout_bytes is not None
                    and self.stdout_bytes > self.max_stdout_bytes
                ):
                    self.reason = "stdout byte limit exceeded"
                elif (
                    self.max_stdin_bytes is not None
                    and self.stdin_bytes > self.max_stdin_bytes
                ):
                    self.reason = "stdin byte limit exceeded"
                elif (
                    self.max_total_comprehension_entries is not None
                    and self.comprehension_entries
                    > self.max_total_comprehension_entries
                ):
                    self.reason = TOTAL_COMPREHENSION_LIMIT_ERROR
                elif (
                    self.max_total_sequence_units is not None
                    and self.sequence_units > self.max_total_sequence_units
                ):
                    self.reason = TOTAL_SEQUENCE_LIMIT_ERROR
                elif (
                    self.max_file_output_bytes is not None
                    and self.file_output_bytes > self.max_file_output_bytes
                ):
                    self.reason = FILE_OUTPUT_LIMIT_ERROR
                elif (
                    self.max_file_input_bytes is not None
                    and self.file_input_bytes > self.max_file_input_bytes
                ):
                    self.reason = FILE_INPUT_LIMIT_ERROR
            self.check()

    def reserve_comprehension_entry(self, count: int) -> None:
        with _STATE_LOCK:
            self.check()
            if count >= self.max_comprehension_entries:
                raise ValueError("Comprehension result limit exceeded")
            assert self.max_total_comprehension_entries is not None
            if self.comprehension_entries >= self.max_total_comprehension_entries:
                self.stop(TOTAL_COMPREHENSION_LIMIT_ERROR)
                self.check()
            # Reserve before guest code can reenter or abandon this projection.
            self.comprehension_entries += 1

    def check_stdout(self, size: int, *, reserve: bool = False) -> None:
        with _STATE_LOCK:
            self.check()
            total = self.stdout_bytes + size
            if self.max_stdout_bytes is not None and total > self.max_stdout_bytes:
                self.stop("stdout byte limit exceeded")
                self.check()
            if reserve:
                self.stdout_bytes = total

    def stdin_remaining(self) -> int:
        with _STATE_LOCK:
            self.check()
            assert self.max_stdin_bytes is not None
            remaining = self.max_stdin_bytes - self.stdin_bytes
            if remaining == 0:
                self.stop("stdin byte limit exceeded")
                self.check()
            return remaining

    def charge_stdin(self, size: int) -> None:
        with _STATE_LOCK:
            self.check()
            self.stdin_bytes += size
            assert self.max_stdin_bytes is not None
            if self.stdin_bytes > self.max_stdin_bytes:
                self.stop("stdin byte limit exceeded")
                self.check()

    def reserve_file_output(self, size: int) -> None:
        with _STATE_LOCK:
            self.check()
            assert self.max_file_output_bytes is not None
            total = self.file_output_bytes + size
            if total > self.max_file_output_bytes:
                self.stop(FILE_OUTPUT_LIMIT_ERROR)
                self.check()
            self.file_output_bytes = total

    def stop(self, reason: str):
        with _STATE_LOCK:
            if self.reason is None:
                self.reason = reason


def execution_diagnostic_token() -> object | None:
    run = _CURRENT_RUN.get()
    return run.diagnostic_token if run is not None else None


def read_file_payload(read: Callable[[int], bytes], size: int) -> bytes:
    """Read within the active run's cumulative budget before exposing any payload."""
    run = _CURRENT_RUN.get()
    if run is None:
        return read(size)
    with _STATE_LOCK:
        run.check()
        assert run.max_file_input_bytes is not None
        remaining = run.max_file_input_bytes - run.file_input_bytes
        if remaining == 0:
            run.stop(FILE_INPUT_LIMIT_ERROR)
            run.check()
    # The run has one owner. A cancellation may arrive while the read is in flight.
    data = read(remaining + 1 if size < 0 else min(size, remaining + 1))
    with _STATE_LOCK:
        run.check()
        if len(data) > remaining:
            run.stop(FILE_INPUT_LIMIT_ERROR)
            run.check()
        run.file_input_bytes += len(data)
    return data


def checkpoint_execution(*, step: bool = False) -> None:
    """Check or charge the active logical run from a runtime helper."""
    run = _CURRENT_RUN.get()
    if run is not None:
        run.check(step=step)


def charge_sequence_result(units: int) -> None:
    """Reserve the full native result before copying, even on immutable reuse."""
    if type(units) is not int or units < 0:
        raise ValueError("Sequence result size must be a nonnegative Int")
    run = _CURRENT_RUN.get()
    if run is None:
        return
    with _STATE_LOCK:
        run.check()
        assert run.max_total_sequence_units is not None
        if units > run.max_total_sequence_units - run.sequence_units:
            run.stop(TOTAL_SEQUENCE_LIMIT_ERROR)
            run.check()
        run.sequence_units += units


def check_integer_arithmetic(
    value: object, other: object = None, *, product: bool = False
) -> None:
    """Limit exact arithmetic in the active run before it can amplify an Int."""
    run = _CURRENT_RUN.get()
    if run is None:
        return
    width = value.bit_length() if type(value) is int else 0
    other_width = other.bit_length() if type(other) is int else 0
    limit = run.max_integer_bits
    # A nonzero product occupies at least this many bits. The one-bit
    # uncertainty near the boundary is resolved by checking the result.
    if max(width, other_width) > limit or (
        product and width and other_width and width + other_width - 1 > limit
    ):
        run.stop(INTEGER_BIT_LIMIT_ERROR)
        run.check()


def active_tasks() -> TaskScope:
    run = _CURRENT_RUN.get()
    if run is None:
        raise ValueError("Tasks require an active execution")
    run.check()
    if run.tasks is None:
        run.tasks = TaskScope(run.check_background)
    return run.tasks


def charge_network(*, operations: int = 0, input_bytes: int = 0) -> None:
    """Debit the current execution before a network operation or guest delivery."""
    run = _CURRENT_RUN.get()
    if run is None:
        return
    with _STATE_LOCK:
        run.check()
        assert run.network_budget is not None
        try:
            run.network_budget.spend(operations=operations, input_bytes=input_bytes)
        except NetworkBudgetExceeded as error:
            run.stop(str(error))
            run.check()


def active_https_streams() -> HttpsStreamScope:
    run = _CURRENT_RUN.get()
    if run is None:
        raise ValueError("HTTPS streams require an active execution")
    run.check()
    if run.https_streams is None:
        run.https_streams = HttpsStreamScope()
    return run.https_streams


class ExecutionDomain:
    """Owned state and scheduler for an interpreter and its file imports.

    One logical run owns every joined domain until its outermost call returns.
    Reentrancy is permitted on its current thread. Only cascade may transfer
    that thread ownership; copying a ContextVar context does not grant it.
    """

    def __init__(self, limits: ExecutionLimits | None = None):
        if limits is not None and type(limits) is not ExecutionLimits:
            raise TypeError("execution_limits must be an ExecutionLimits value")
        self.limits = limits if limits is not None else ExecutionLimits()
        self.executor = ThreadPoolExecutor(max_workers=4)
        self._active: _ExecutionRun | None = None
        self._closed = False

    @contextmanager
    def enter(self, *, call=False):
        run = _CURRENT_RUN.get()
        outer = run is None
        if run is None:
            run = _ExecutionRun()
        token = _CURRENT_RUN.set(run)
        entered_call = False
        try:
            run.join(self)
            if call:
                if run.call_depth >= (run.max_call_depth or 0):
                    run.stop("call depth limit exceeded")
                    run.check()
                run.call_depth += 1
                entered_call = True
                run.check(step=True)
            yield
            run.check()
        except RecursionError as error:
            # Python's own stack ceiling may be lower than a configured limit.
            run.stop("host recursion limit exceeded")
            raise ExecutionStopped(
                run.reason or "host recursion limit exceeded", run.steps
            ) from error
        except Exception:
            run.check()
            raise
        finally:
            if entered_call:
                run.call_depth -= 1
            _CURRENT_RUN.reset(token)
            if outer:
                try:
                    try:
                        if run.https_streams is not None:
                            run.https_streams.close()
                    finally:
                        if run.tasks is not None:
                            run.tasks.close()
                finally:
                    with _STATE_LOCK:
                        run.finished = True
                        for domain in run.domains:
                            domain._active = None

    def checkpoint(self, *, step=False):
        checkpoint_execution(step=step)

    @contextmanager
    def importing_source(self) -> Iterator[SourceImportBudget]:
        """Lend the shared import allowance without exposing it to guest handlers."""
        with self.enter():
            run = _CURRENT_RUN.get()
            assert run is not None
            try:
                with run.source_imports.importing():
                    yield run.source_imports
            except SourceImportLimitError as error:
                run.stop(str(error))
                run.check()

    def check_stdout_size(self, size: int) -> None:
        """Check a prospective record against the live balance without spending."""
        run = _CURRENT_RUN.get()
        if run is not None:
            run.check_stdout(size)

    def prepare_stdout(self, record: str | None = None) -> None:
        """Check space for a record, or reserve its exact canonical UTF-8 size."""
        run = _CURRENT_RUN.get()
        if run is not None:
            if record is None:
                run.check_stdout(1)
            else:
                # UTF-8 needs at least one byte per scalar. Reject impossible
                # records before allocating an encoded copy.
                run.check_stdout(len(record))
                run.check_stdout(len(record.encode("utf-8")), reserve=True)

    def check_comprehension_entry(self, count: int) -> None:
        """Check local capacity and reserve one projection inside a live run."""
        run = _CURRENT_RUN.get()
        if run is not None:
            run.reserve_comprehension_entry(count)
        elif count >= self.limits.max_comprehension_entries:
            raise ValueError("Comprehension result limit exceeded")

    def stdin_remaining(self) -> int:
        """Stop an admitted read before touching stdin if its byte allowance is spent."""
        run = _CURRENT_RUN.get()
        assert run is not None
        return run.stdin_remaining()

    def charge_stdin(self, size: int) -> None:
        """Record bytes consumed, including those of a line that cannot be decoded."""
        run = _CURRENT_RUN.get()
        assert run is not None
        run.charge_stdin(size)

    def reserve_file_output(self, size: int) -> None:
        """Charge admitted file bytes before opening or staging a destination."""
        run = _CURRENT_RUN.get()
        assert run is not None
        run.reserve_file_output(size)

    def remaining_steps(self) -> int | None:
        """Read the current logical run's unspent step allowance."""
        run = _CURRENT_RUN.get()
        if run is None:
            return None
        run.check()
        if run.max_steps is None:
            return None
        return max(0, run.max_steps - run.steps)

    def cancel(self) -> bool:
        """Signal the active logical run and its cancellable worker scopes."""
        with _STATE_LOCK:
            if self._active is None:
                return False
            self._active.stop("cancelled")
            return True

    def close(self):
        """Close an idle domain; cancel and await active work before closing."""
        with _STATE_LOCK:
            if self._closed:
                return
            if self._active is not None:
                raise ExecutionBusyError(
                    "cannot close an active execution; cancel and await it first"
                )
            self._closed = True
        self.executor.shutdown(wait=True, cancel_futures=True)

    def cascade(self, function, *args):
        run = _CURRENT_RUN.get()
        if run is None:
            with self.enter():
                return self.cascade(function, *args)
        run.check()
        if run.worker:
            # Cascade returns the awaited value. Work-first nesting preserves
            # that contract without blocking every worker on another worker.
            result = function(*args)
            run.check()
            return result
        context = copy_context()
        caller_thread = get_ident()
        with _STATE_LOCK:
            run.thread_id = None

        def execute():
            with _STATE_LOCK:
                run.thread_id = get_ident()
                run.worker = True
            try:
                run.check()
                result = function(*args)
                run.check()
                return result
            finally:
                with _STATE_LOCK:
                    run.worker = False
                    run.thread_id = None

        try:
            future = self.executor.submit(context.run, execute)
            try:
                return future.result()
            except BaseException:
                # Interrupting the waiting caller must not free mutable state
                # while its worker is still using it. Await this same handle.
                if not future.done():
                    run.stop("caller interrupted")
                    while not future.done():
                        try:
                            future.result()
                        except BaseException:
                            continue
                raise
        finally:
            with _STATE_LOCK:
                run.thread_id = caller_thread


EXECUTION_MODES = frozenset({"core", "governed", "strict", "pure"})


def resolve_execution_mode(
    declared_mode: str | None = None,
    mode: str | None = None,
    *,
    allow_ungoverned: bool = False,
    force_mode: bool = False,
) -> tuple[str, bool]:
    """Return semantic mode and the minimum required governance posture.

    Only an explicit trusted-host opt-out can permit ungoverned execution.
    A governed request or declaration strengthens even that opt-out. Strict
    initialization and pure-effect semantics remain separate from governance.
    """
    if type(allow_ungoverned) is not bool or type(force_mode) is not bool:
        raise TypeError("execution posture options must be Bool values")
    for candidate in (declared_mode, mode):
        if candidate is not None and (
            type(candidate) is not str or candidate not in EXECUTION_MODES
        ):
            raise ValueError(f"unsupported execution mode: {candidate!r}")
    requested = (
        mode if mode is not None else ("core" if allow_ungoverned else "governed")
    )
    semantic = requested if force_mode or declared_mode is None else declared_mode
    governed = (
        not allow_ungoverned or requested == "governed" or declared_mode == "governed"
    )
    return semantic, governed

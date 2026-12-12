"""Replayable, governed cursors for bounded HTTPS response bodies."""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from secrets import token_hex
from subprocess import Popen
from time import monotonic_ns

from utf.thirsty_lang import https_tools
from utf.thirsty_lang.network_worker import launch_worker
from utf.thirsty_lang.unfold_value import UnfoldValue

MODULE = "thirst::https_stream"
TARGET_PREFIX = f"{MODULE}.get:"
OPEN_OP, PULL_OP, CLOSE_OP = "https-stream-open", "https-stream-pull", "https-stream-close"
OPS = (OPEN_OP, PULL_OP, CLOSE_OP)
DEFAULT_CHUNK_BYTES = 16 * 1024
BYTES_PER_STEP = 256
MAX_OPEN_STREAMS = 4


@dataclass(frozen=True, slots=True)
class StreamRequest:
    request: https_tools.HttpsRequest
    chunk_bytes: int

    @property
    def target(self) -> str:
        return TARGET_PREFIX + self.request.policy_target.removeprefix(https_tools.TARGET_PREFIX)


def _check_chunk_size(value: object) -> int:
    if type(value) is not int or not 1 <= value <= https_tools.MAX_STREAM_CHUNK_BYTES:
        raise ValueError(
            f"HTTPS stream chunk size must be an Int from 1 to {https_tools.MAX_STREAM_CHUNK_BYTES}"
        )
    return value


def prepare(
    url: object, peer: object, timeout_ms: object, max_bytes: object, chunk_bytes: object,
) -> StreamRequest:
    chunk = _check_chunk_size(chunk_bytes)
    return StreamRequest(https_tools.prepare_get(url, peer, timeout_ms, max_bytes), chunk)


def _exchange(worker: Popen[bytes], instruction: bytes, limit: int) -> tuple[int, bytes]:
    assert worker.stdin is not None and worker.stdout is not None
    worker.stdin.write(instruction)
    worker.stdin.flush()
    header = worker.stdout.read(https_tools.STREAM_HEADER.size)
    if len(header) != https_tools.STREAM_HEADER.size:
        raise ValueError("HTTPS stream worker closed before replying")
    kind, length = https_tools.STREAM_HEADER.unpack(header)
    if (
        (kind == https_tools.STREAM_EOF and length != 0)
        or (kind == https_tools.STREAM_DATA and length > limit)
        or (kind == https_tools.STREAM_ERROR and not 0 < length <= https_tools.STREAM_ERROR_LIMIT)
        or kind not in {https_tools.STREAM_EOF, https_tools.STREAM_DATA, https_tools.STREAM_ERROR}
    ):
        raise ValueError("Invalid HTTPS stream worker frame")
    payload = worker.stdout.read(length)
    if len(payload) != length:
        raise ValueError("Truncated HTTPS stream worker frame")
    if kind == https_tools.STREAM_ERROR:
        if any(byte < 32 or byte > 126 for byte in payload):
            raise ValueError("Invalid HTTPS stream worker diagnostic")
        raise ValueError(payload.decode("ascii"))
    return kind, payload


class _ResponseWorker:
    def __init__(self, stream: StreamRequest, checkpoint: Callable[[], None]) -> None:
        request = stream.request
        self._deadline = monotonic_ns() + request.timeout_ms * 1_000_000
        self._remaining_bytes = request.max_bytes
        self._chunk_bytes = stream.chunk_bytes
        self._pipes = ThreadPoolExecutor(max_workers=1)
        try:
            checkpoint()
            self._worker = launch_worker(https_tools.__file__)
        except BaseException:
            self._pipes.shutdown(wait=True)
            raise
        try:
            payload = json.dumps(
                (https_tools.worker_arguments(request), request.max_bytes, self._chunk_bytes, self._deadline),
                ensure_ascii=True,
            ).encode("ascii")
            if self._request(b"\x02" + payload + b"\n", 0, checkpoint) != (https_tools.STREAM_DATA, b""):
                raise ValueError("Invalid HTTPS stream open reply")
        except BaseException:
            self.close()
            raise

    def _seconds_remaining(self) -> float:
        remaining_ns = self._deadline - monotonic_ns()
        if remaining_ns <= 0:
            raise TimeoutError("HTTPS stream timed out")
        return remaining_ns / 1_000_000_000

    def _request(
        self, instruction: bytes, limit: int, checkpoint: Callable[[], None],
    ) -> tuple[int, bytes]:
        checkpoint()
        self._seconds_remaining()
        reply = self._pipes.submit(_exchange, self._worker, instruction, limit)
        while True:
            checkpoint()
            remaining = self._seconds_remaining()
            try:
                result = reply.result(timeout=min(0.05, remaining))
                break
            except TimeoutError:
                if reply.done():
                    result = reply.result()
                    break
            except (OSError, ValueError):
                # An expiry can close a pipe before the waiting thread wakes.
                checkpoint()
                self._seconds_remaining()
                raise
        checkpoint()
        self._seconds_remaining()
        return result

    def pull(self, checkpoint: Callable[[], None]) -> bytes | None:
        kind, payload = self._request(
            b"\x01", min(self._remaining_bytes, self._chunk_bytes), checkpoint,
        )
        if kind == https_tools.STREAM_EOF:
            return None
        if not payload:
            raise ValueError("HTTPS stream returned an empty body chunk")
        self._remaining_bytes -= len(payload)
        return payload

    def close(self) -> None:
        if self._worker.poll() is None:
            with suppress(ProcessLookupError):
                self._worker.kill()
        self._worker.wait()
        self._pipes.shutdown(wait=True, cancel_futures=True)
        assert self._worker.stdin is not None and self._worker.stdout is not None
        with suppress(OSError):
            self._worker.stdin.close()
        with suppress(OSError):
            self._worker.stdout.close()


@dataclass(frozen=True, slots=True)
class _ActiveStream:
    worker: _ResponseWorker
    target: str
    subject: str | None


class HttpsStreamScope:
    """Own the active connections of one serial reference or Node run."""

    def __init__(self) -> None:
        self._active: dict[str, _ActiveStream] = {}
        self._closed = False

    def open(
        self, request: StreamRequest, checkpoint: Callable[[], None], *,
        subject: str | None = None,
    ) -> str:
        if self._closed:
            raise ValueError("HTTPS stream scope is closed")
        if len(self._active) >= MAX_OPEN_STREAMS:
            raise ValueError("Active HTTPS stream limit exceeded")
        ticket = token_hex(16)
        while ticket in self._active:
            ticket = token_hex(16)
        worker = _ResponseWorker(request, checkpoint)
        self._active[ticket] = _ActiveStream(worker, request.target, subject)
        return ticket

    def _find(self, ticket: str, subject: str | None) -> _ActiveStream | None:
        entry = self._active.get(ticket)
        return entry if entry is not None and entry.subject == subject else None

    def target(self, ticket: str, *, subject: str | None = None) -> str:
        active = self._find(ticket, subject)
        if active is None:
            raise ValueError("HTTPS stream is not active in this run")
        return active.target

    def pull(
        self, ticket: str, checkpoint: Callable[[], None], *,
        subject: str | None = None,
        authorize_delivery: Callable[[bytes | None], None] | None = None,
    ) -> bytes | None:
        active = self._find(ticket, subject)
        if active is None:
            raise ValueError("HTTPS stream is not active in this run")
        try:
            chunk = active.worker.pull(checkpoint)
            if authorize_delivery is not None:
                authorize_delivery(chunk)
            checkpoint()
            active.worker._seconds_remaining()
            if self._find(ticket, subject) is not active:
                raise ValueError("HTTPS stream is not active in this run")
        except BaseException:
            self.release(ticket, subject=subject)
            raise
        if chunk is None:
            self.release(ticket, subject=subject)
        return chunk

    def release(self, ticket: str, *, subject: str | None = None) -> None:
        if self._find(ticket, subject) is not None:
            self._active.pop(ticket).worker.close()

    def close(self) -> None:
        self._closed = True
        with ExitStack() as streams:
            for ticket, active in self._active.items():
                streams.callback(self.release, ticket, subject=active.subject)


def get(
    url: str,
    peer: str,
    timeout_ms: int = https_tools.DEFAULT_TIMEOUT_MS,
    max_bytes: int = https_tools.MAX_BODY_BYTES,
    chunk_bytes: int = DEFAULT_CHUNK_BYTES,
    *,
    authorize: Callable[[str], None] | None = None,
    bind: Callable | None = None,
) -> UnfoldValue:
    """Construct a stream that opens a fresh dial only when traversed."""
    from utf.thirsty_lang.execution import (
        active_https_streams,
        charge_network,
        checkpoint_execution,
    )
    from utf.thirsty_lang.generator_cursor import GeneratorState
    from utf.thirsty_lang.stream_tools import owned_stream

    if type(url) is not str or type(peer) is not str:
        raise TypeError("Expected an HTTPS URL and numeric peer")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= https_tools.MAX_TIMEOUT_MS:
        raise ValueError("Invalid HTTPS stream timeout")
    if type(max_bytes) is not int or not 0 <= max_bytes <= https_tools.MAX_BODY_BYTES:
        raise ValueError("Invalid HTTPS stream body limit")
    _check_chunk_size(chunk_bytes)

    def traverse(_state: GeneratorState) -> Generator[object, None, None]:
        request = prepare(url, peer, timeout_ms, max_bytes, chunk_bytes)
        scope = active_https_streams()
        if authorize is not None:
            authorize(request.target)
        charge_network(operations=1)
        ticket = scope.open(request, checkpoint_execution)
        def authorize_delivery(chunk: bytes | None) -> None:
            if chunk is not None:
                for _ in range(0, len(chunk), BYTES_PER_STEP):
                    checkpoint_execution(step=True)
            if authorize is not None:
                authorize(request.target)

        try:
            while True:
                if authorize is not None:
                    authorize(request.target)
                chunk = scope.pull(ticket, checkpoint_execution, authorize_delivery=authorize_delivery)
                if chunk is None:
                    return
                charge_network(input_bytes=len(chunk))
                yield chunk
        finally:
            scope.release(ticket)

    return owned_stream(traverse, bind)


def exports() -> dict:
    return {"get": get}

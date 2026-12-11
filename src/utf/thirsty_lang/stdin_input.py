"""Host-selected standard input without reads ahead of TARL admission."""

import os
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from utf.thirsty_lang.execution import ExecutionDomain, ExecutionError
from utf.thirsty_lang.stdin_worker import (
    FRAME_COUNT_BYTES,
    STDIN_LINE_LIMIT,
    LineStatus,
    read_line,
)

_PIPE_WORKER = Path(__file__).with_name("stdin_worker.py")


class _StdinSession:
    def __init__(self) -> None:
        self.fd: int | None = None
        self.pipe = False
        self.oversized = False

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)

    def _open_redirected(self) -> int | None:
        try:
            if sys.stdin is None or sys.stdin.isatty():
                return None
            source = sys.stdin.fileno()
        except (OSError, AttributeError):
            return None
        fd = os.dup(source)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.setmode(fd, os.O_BINARY)
            self.pipe = stat.S_ISFIFO(os.fstat(fd).st_mode)
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        return fd

    def read(self, domain: ExecutionDomain) -> str:
        if self.oversized:
            raise ValueError("stdin is unavailable after an oversized line")
        allowance = domain.stdin_remaining()
        fd = self.fd if self.fd is not None else self._open_redirected()
        if fd is None:
            return _read_host_line(domain)

        budget = min(allowance, STDIN_LINE_LIMIT + 1)
        if self.pipe:
            status, consumed, line = _read_pipe_line(fd, domain, budget)
        else:
            status, _, consumed, line = read_line(
                fd, budget, before_read=lambda: domain.checkpoint(step=True)
            )
        domain.charge_stdin(consumed)
        if status is LineStatus.READ_LIMIT:
            domain.checkpoint(step=True)
            domain.stdin_remaining()
            raise ExecutionError("stdin reader exhausted its allowance")
        if status is LineStatus.EOF:
            raise EOFError("end of stdin")
        if status is LineStatus.OVERSIZED:
            self.oversized = True
            raise ValueError("stdin line exceeds the byte limit")
        return line.decode("utf-8", errors="strict")


def _read_pipe_line(
    fd: int, domain: ExecutionDomain, budget: int
) -> tuple[LineStatus, int, bytes]:
    remaining = domain.remaining_steps()
    if remaining == 0:
        domain.checkpoint(step=True)
    if remaining is not None:
        budget = min(remaining, budget)

    try:
        process = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(_PIPE_WORKER), str(budget)],
            stdin=fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise ExecutionError("stdin reader could not start") from error
    with process:
        try:
            while True:
                domain.checkpoint()
                try:
                    frame, _ = process.communicate(timeout=0.02)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.communicate()
            raise

    domain.checkpoint()
    try:
        status = LineStatus(process.returncode)
    except ValueError as error:
        raise ExecutionError("stdin reader failed") from error
    header_size = 2 * FRAME_COUNT_BYTES
    attempts = int.from_bytes(frame[:FRAME_COUNT_BYTES], "little")
    consumed = int.from_bytes(frame[FRAME_COUNT_BYTES:header_size], "little")
    line = frame[header_size:]
    if (
        len(frame) < header_size
        or not 1 <= attempts <= budget
        or len(line) > min(consumed, STDIN_LINE_LIMIT)
        or (status is LineStatus.EOF and (attempts != 1 or consumed != 0))
        or (status is LineStatus.LINE and consumed not in (attempts - 1, attempts))
        or (
            status in (LineStatus.OVERSIZED, LineStatus.READ_LIMIT)
            and consumed != attempts
        )
        or (status is not LineStatus.LINE and line)
        or (status is LineStatus.READ_LIMIT and attempts != budget)
    ):
        raise ExecutionError("stdin reader returned an invalid result")
    for _ in range(attempts):
        domain.checkpoint(step=True)
    return status, consumed, line


_STDIN_SESSION: ContextVar[_StdinSession | None] = ContextVar(
    "thirsty_stdin_session", default=None
)


@contextmanager
def governed_stdin() -> Iterator[None]:
    session = _StdinSession()
    token = _STDIN_SESSION.set(session)
    try:
        yield
    finally:
        _STDIN_SESSION.reset(token)
        session.close()


def _read_host_line(domain: ExecutionDomain) -> str:
    line = input()
    # Interactive and embedded input() supplies text with the newline removed.
    # Meter its UTF-8 representation, including one canonical line terminator.
    domain.charge_stdin(len(line) + 1)
    byte_count = len(line.encode("utf-8")) + 1
    domain.charge_stdin(byte_count - len(line) - 1)
    return line


def read_stdin_line(domain: ExecutionDomain) -> str:
    with domain.enter():
        session = _STDIN_SESSION.get()
        if session is not None:
            return session.read(domain)
        domain.stdin_remaining()
        return _read_host_line(domain)

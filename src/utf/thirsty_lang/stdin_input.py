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
        fd = self.fd if self.fd is not None else self._open_redirected()
        if fd is None:
            return input()
        if self.pipe:
            status, line = _read_pipe_line(fd, domain)
        else:
            status, _, line = read_line(
                fd,
                STDIN_LINE_LIMIT + 1,
                before_read=lambda: domain.checkpoint(step=True),
            )
        if status is LineStatus.EOF:
            raise EOFError("end of stdin")
        if status is LineStatus.OVERSIZED:
            self.oversized = True
            raise ValueError("stdin line exceeds the byte limit")
        return line.decode("utf-8", errors="strict")


def _read_pipe_line(fd: int, domain: ExecutionDomain) -> tuple[LineStatus, bytes]:
    remaining = domain.remaining_steps()
    if remaining == 0:
        domain.checkpoint(step=True)
    budget = STDIN_LINE_LIMIT + 1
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
    attempts = int.from_bytes(frame[:FRAME_COUNT_BYTES], "little")
    line = frame[FRAME_COUNT_BYTES:]
    if (
        len(frame) < FRAME_COUNT_BYTES
        or not 1 <= attempts <= budget
        or len(line) > min(attempts, STDIN_LINE_LIMIT)
        or (status is not LineStatus.LINE and line)
        or (status is LineStatus.STEP_LIMIT and attempts != budget)
    ):
        raise ExecutionError("stdin reader returned an invalid result")
    for _ in range(attempts):
        domain.checkpoint(step=True)
    if status is LineStatus.STEP_LIMIT:
        domain.checkpoint(step=True)
        raise ExecutionError("stdin reader exhausted its allowance")
    return status, line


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


def read_stdin_line(domain: ExecutionDomain) -> str:
    session = _STDIN_SESSION.get()
    return session.read(domain) if session is not None else input()

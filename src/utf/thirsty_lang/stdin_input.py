"""Host-selected standard input without reads ahead of TARL admission."""

import os
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

STDIN_LINE_LIMIT = 65_536

Checkpoint = Callable[..., None]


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

    def read(self, checkpoint: Checkpoint) -> str:
        if self.oversized:
            raise ValueError("stdin is unavailable after an oversized line")
        fd = self.fd if self.fd is not None else self._open_redirected()
        if fd is None:
            return input()
        line = bytearray()
        while True:
            if self.pipe and not _pipe_ready(fd, checkpoint):
                byte = b""
            else:
                checkpoint(step=True)
                byte = os.read(fd, 1)
            if not byte:
                if not line:
                    raise EOFError("end of stdin")
                break
            if byte == b"\n":
                if line.endswith(b"\r"):
                    line.pop()
                break
            if len(line) >= STDIN_LINE_LIMIT:
                self.oversized = True
                raise ValueError("stdin line exceeds the byte limit")
            line.extend(byte)
        return line.decode("utf-8", errors="strict")


if sys.platform == "win32":
    import ctypes as c
    import msvcrt
    from ctypes import wintypes as win
    from time import sleep

    _peek = c.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    _peek.argtypes = [
        win.HANDLE,
        win.LPVOID,
        win.DWORD,
        c.POINTER(win.DWORD),
        c.POINTER(win.DWORD),
        c.POINTER(win.DWORD),
    ]
    _peek.restype = win.BOOL

    def _pipe_ready(fd: int, checkpoint: Checkpoint) -> bool:
        handle = msvcrt.get_osfhandle(fd)
        available = win.DWORD()
        while True:
            checkpoint()
            if not _peek(handle, None, 0, None, c.byref(available), None):
                error = c.get_last_error()
                if error in (109, 233):  # Broken or disconnected pipe.
                    return False
                raise c.WinError(error)
            if available.value:
                return True
            sleep(0.01)
else:
    import select

    def _pipe_ready(fd: int, checkpoint: Checkpoint) -> bool:
        while True:
            checkpoint()
            readable, _, _ = select.select([fd], [], [], 0.01)
            if readable:
                return True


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


def read_stdin_line(checkpoint: Checkpoint) -> str:
    session = _STDIN_SESSION.get()
    return session.read(checkpoint) if session is not None else input()

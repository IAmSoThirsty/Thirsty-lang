"""Read one authorized byte-bounded line from a pipe or a file."""

import os
import sys
from collections.abc import Callable
from enum import IntEnum

STDIN_LINE_LIMIT = 65_536
FRAME_COUNT_BYTES = 4


class LineStatus(IntEnum):
    LINE = 0
    EOF = 3
    OVERSIZED = 4
    READ_LIMIT = 5


def read_line(
    fd: int, budget: int, *, before_read: Callable[[], None] | None = None
) -> tuple[LineStatus, int, int, bytes]:
    line = bytearray()
    for attempts in range(1, budget + 1):
        if before_read is not None:
            before_read()
        byte = os.read(fd, 1)
        if not byte:
            if not line:
                return LineStatus.EOF, attempts, 0, b""
            return LineStatus.LINE, attempts, attempts - 1, bytes(line)
        if byte == b"\n":
            if line.endswith(b"\r"):
                line.pop()
            return LineStatus.LINE, attempts, attempts, bytes(line)
        if len(line) >= STDIN_LINE_LIMIT:
            return LineStatus.OVERSIZED, attempts, attempts, b""
        line.extend(byte)
    return LineStatus.READ_LIMIT, budget, budget, b""


def main() -> int:
    budget = int(sys.argv[1])
    if not 1 <= budget <= STDIN_LINE_LIMIT + 1:
        raise ValueError("Invalid stdin worker budget")
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(0, os.O_BINARY)
    status, attempts, consumed, line = read_line(0, budget)
    sys.stdout.buffer.write(
        attempts.to_bytes(FRAME_COUNT_BYTES, "little")
        + consumed.to_bytes(FRAME_COUNT_BYTES, "little")
        + line
    )
    return status


if __name__ == "__main__":
    sys.exit(main())

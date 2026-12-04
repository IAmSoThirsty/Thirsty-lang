"""Framing for the local UTF language servers."""

import json
from typing import BinaryIO

_HEADER_LIMIT = 4096


class InvalidFrame(ValueError):
    """The next protocol frame cannot be read safely."""


def read_body(stream: BinaryIO, *, limit: int) -> bytes | None:
    """Read one bounded UTF-8 message body, or return None at a clean EOF."""
    remaining = _HEADER_LIMIT
    length = None
    while True:
        line = stream.readline(remaining + 1)
        if not line and remaining == _HEADER_LIMIT:
            return None
        if not line.endswith(b"\r\n") or len(line) > remaining:
            raise InvalidFrame("Invalid or oversized LSP header")
        remaining -= len(line)
        if line == b"\r\n":
            break
        key, separator, value = line[:-2].partition(b":")
        if not separator or not key or not line.isascii():
            raise InvalidFrame("Invalid LSP header field")
        if key.lower() == b"content-length":
            digits = value.strip()
            if length is not None or not digits.isdigit() or len(digits) > 10:
                raise InvalidFrame("Invalid LSP Content-Length")
            length = int(digits)
            if length > limit:
                raise InvalidFrame("LSP message exceeds the byte limit")
    if length is None:
        raise InvalidFrame("Missing LSP Content-Length")
    body = stream.read(length)
    if len(body) != length:
        raise InvalidFrame("Truncated LSP message body")
    return body


def write_message(stream: BinaryIO, msg: dict) -> None:
    """Write a JSON-RPC message with the byte length required by LSP."""
    body = json.dumps(msg, separators=(",", ":")).encode("utf-8")
    header = f"Content-Length: {len(body)}\r\n\r\n".encode()
    stream.write(header + body)
    stream.flush()

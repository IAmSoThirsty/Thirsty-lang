"""Bounded UTF-8 line cursors over the governed positioned file adapter."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from utf.thirsty_lang.execution import checkpoint_execution
from utf.thirsty_lang.js_input import (
    file_chunk_offset,
    file_parts,
    governed_file_chunk,
)
from utf.thirsty_lang.unfold_value import Step, UnfoldValue, unfold

DEFAULT_CHUNK_BYTES = 16 * 1024
MAX_CHUNK_BYTES = 64 * 1024
MAX_LINE_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class _Cursor:
    root: Path | None = None
    data: bytes = b""
    index: int = 0
    offset: int = 0
    eof: bool = False


def read_lines(
    path: str,
    chunk_bytes: int = DEFAULT_CHUNK_BYTES,
    max_line_bytes: int = MAX_LINE_BYTES,
    *,
    authorize_path: Callable[[str], None] | None = None,
    bind: Callable[[Step], Step] | None = None,
) -> UnfoldValue:
    """Return a replayable lazy sequence with bounded retained file data."""
    parts = file_parts(path)
    if type(chunk_bytes) is not int or not 1 <= chunk_bytes <= MAX_CHUNK_BYTES:
        raise ValueError(
            f"File line chunk size must be an Int from 1 to {MAX_CHUNK_BYTES}"
        )
    if type(max_line_bytes) is not int or not 1 <= max_line_bytes <= MAX_LINE_BYTES:
        raise ValueError(f"File line limit must be an Int from 1 to {MAX_LINE_BYTES}")

    def advance(state: object) -> list[object] | None:
        cursor = cast(_Cursor, state)
        if cursor.eof:
            return None
        root = cursor.root if cursor.root is not None else Path.cwd()
        data, index, offset = cursor.data, cursor.index, cursor.offset
        if index < len(data) and authorize_path is not None:
            authorize_path(str(root.joinpath(*parts)))
        checkpoint_execution()
        line = bytearray()
        while True:
            end = data.find(b"\n", index)
            stop = len(data) if end == -1 else end
            if stop - index > max_line_bytes - len(line):
                raise ValueError("UTF-8 file line exceeds its byte limit")
            line.extend(memoryview(data)[index:stop])
            if end != -1:
                if line.endswith(b"\r"):
                    line.pop()
                return [line.decode("utf-8"), _Cursor(root, data, end + 1, offset)]
            data = governed_file_chunk(
                parts,
                file_chunk_offset(offset),
                chunk_bytes,
                root=root,
                authorize_path=authorize_path,
            )
            if not data:
                return (
                    [line.decode("utf-8"), _Cursor(root, offset=offset, eof=True)]
                    if line
                    else None
                )
            offset += len(data)
            index = 0

    return unfold(_Cursor(), advance, bind=bind)

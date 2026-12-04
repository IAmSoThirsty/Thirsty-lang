"""Limits for reading and analyzing one Thirsty-Lang source unit."""

from collections.abc import Iterable, Iterator
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import BinaryIO

from utf.thirsty_lang.diagnostics import Diagnostic

MAX_SOURCE_BYTES = 1_048_576
MAX_SOURCE_TOKENS = 65_536
MAX_SYNTAX_DEPTH = 48
MAX_AST_DEPTH = 64
MAX_AST_NODES = 65_536
MAX_FRONTEND_DIAGNOSTICS = 64


class SourceLimitError(ValueError):
    """A source unit exceeded a frontend resource bound."""


def _byte_limit_error() -> SourceLimitError:
    return SourceLimitError(f"source exceeds the {MAX_SOURCE_BYTES}-byte UTF-8 limit")


def read_source_stream(stream: BinaryIO) -> bytes:
    """Read at most the limit plus one witness byte, before decoding."""
    content = stream.read(MAX_SOURCE_BYTES + 1)
    if len(content) > MAX_SOURCE_BYTES:
        raise _byte_limit_error()
    return content


def read_source_bytes(path: str | Path) -> bytes:
    with open(path, "rb") as stream:
        return read_source_stream(stream)


def normalize_source(text: str) -> str:
    """Use universal newlines for the source presented to the compiler."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_source_text(path: str | Path) -> str:
    return normalize_source(read_source_bytes(path).decode("utf-8"))


def check_source_text(text: str) -> None:
    # Fast rejection without allocating an encoded copy for an oversized
    # string. Each Unicode scalar contributes at least one UTF-8 byte.
    if len(text) > MAX_SOURCE_BYTES or len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise _byte_limit_error()


class BoundedDiagnostics(list[Diagnostic]):
    """Stop analysis when emitting another frontend diagnostic would exceed the cap."""

    def append(self, item: Diagnostic) -> None:
        if len(self) == MAX_FRONTEND_DIAGNOSTICS:
            raise SourceLimitError(
                f"source exceeds {MAX_FRONTEND_DIAGNOSTICS} diagnostics in one frontend pass"
            )
        super().append(item)

    def extend(self, items: Iterable[Diagnostic]) -> None:
        for item in items:
            self.append(item)


def check_ast_bounds(root: object) -> None:
    """Check the tree before recursive downstream visitors, including flat operator chains."""
    pending: list[tuple[Iterator[object], int]] = [(iter((root,)), 1)]
    visited = 0
    while pending:
        children, depth = pending[-1]
        try:
            node = next(children)
        except StopIteration:
            pending.pop()
            continue
        if isinstance(node, (tuple, list)):
            if depth > MAX_AST_DEPTH:
                raise SourceLimitError(f"AST nesting exceeds {MAX_AST_DEPTH} levels")
            pending.append((iter(node), depth + 1))
        elif is_dataclass(node) and not isinstance(node, type):
            if depth > MAX_AST_DEPTH:
                raise SourceLimitError(f"AST nesting exceeds {MAX_AST_DEPTH} levels")
            visited += 1
            if visited > MAX_AST_NODES:
                raise SourceLimitError(f"AST exceeds {MAX_AST_NODES} nodes")
            members = tuple(
                getattr(node, field.name)
                for field in fields(node)
                if field.name != "span"
            )
            pending.append((iter(members), depth + 1))

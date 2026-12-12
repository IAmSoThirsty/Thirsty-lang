"""Limits for reading and analyzing one Thirsty-Lang source unit."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import BinaryIO

from utf.thirsty_lang.ast import (
    DictComprehension,
    ReservoirComprehension,
    SetComprehension,
)
from utf.thirsty_lang.diagnostics import Diagnostic

MAX_SOURCE_BYTES = 1_048_576
MAX_SOURCE_TOKENS = 65_536
MAX_SYNTAX_DEPTH = 48
MAX_AST_DEPTH = 64
MAX_AST_NODES = 65_536
MAX_FRONTEND_DIAGNOSTICS = 64
MAX_SOURCE_IMPORTS = 48
MAX_SOURCE_IMPORT_DEPTH = 12
MAX_SOURCE_IMPORT_BYTES = 4 * 1024 * 1024


class SourceLimitError(ValueError):
    """A source unit exceeded a frontend resource bound."""


class SourceImportLimitError(SourceLimitError):
    """The source import graph exceeded its shared allowance."""


class SourceImportBudget:
    """Account for dependency attempts, live nesting and bytes in one run."""

    def __init__(self) -> None:
        self._attempts = 0
        self._depth = 0
        self._remaining = MAX_SOURCE_IMPORT_BYTES

    @contextmanager
    def importing(self) -> Iterator[None]:
        if self._attempts >= MAX_SOURCE_IMPORTS:
            raise SourceImportLimitError(
                f"source import graph exceeds {MAX_SOURCE_IMPORTS} import attempts"
            )
        if self._depth >= MAX_SOURCE_IMPORT_DEPTH:
            raise SourceImportLimitError(
                f"source import graph exceeds its nesting limit of {MAX_SOURCE_IMPORT_DEPTH}"
            )
        self._attempts += 1
        self._depth += 1
        try:
            yield
        finally:
            self._depth -= 1

    def charge(self, size: int) -> None:
        if size > self._remaining:
            raise SourceImportLimitError(
                f"source import graph exceeds its total byte limit of {MAX_SOURCE_IMPORT_BYTES}"
            )
        self._remaining -= size

    def read(self, stream: BinaryIO, file_limit: int) -> bytes:
        # One witness byte distinguishes EOF from overflow at either ceiling.
        content = stream.read(min(file_limit, self._remaining) + 1)
        self.charge(len(content))
        return content


def _byte_limit_error() -> SourceLimitError:
    return SourceLimitError(f"source exceeds the {MAX_SOURCE_BYTES}-byte UTF-8 limit")


def read_source_stream(
    stream: BinaryIO, *, budget: SourceImportBudget | None = None
) -> bytes:
    """Read at most the limit plus one witness byte, before decoding."""
    content = (
        stream.read(MAX_SOURCE_BYTES + 1)
        if budget is None
        else budget.read(stream, MAX_SOURCE_BYTES)
    )
    if len(content) > MAX_SOURCE_BYTES:
        raise _byte_limit_error()
    return content


def read_source_bytes(
    path: str | Path, *, budget: SourceImportBudget | None = None
) -> bytes:
    with open(path, "rb") as stream:
        return read_source_stream(stream, budget=budget)


def normalize_source(text: str) -> str:
    """Use universal newlines for the source presented to the compiler."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_source_text(
    path: str | Path, *, budget: SourceImportBudget | None = None
) -> str:
    return normalize_source(read_source_bytes(path, budget=budget).decode("utf-8"))


def check_source_text(text: str) -> int:
    # Fast rejection without allocating an encoded copy for an oversized
    # string. Each Unicode scalar contributes at least one UTF-8 byte.
    if len(text) > MAX_SOURCE_BYTES:
        raise _byte_limit_error()
    size = len(text.encode("utf-8"))
    if size > MAX_SOURCE_BYTES:
        raise _byte_limit_error()
    return size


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
    """Validate source before recursive visitors, including flat operator chains."""
    for _ in walk_ast(root, max_nodes=MAX_AST_NODES):
        pass


def walk_ast(
    root: object,
    *,
    max_nodes: int,
    max_items: int | None = None,
) -> Iterator[object]:
    """Yield syntax nodes in traversal order under structural and traversal bounds."""
    pending: list[tuple[Iterator[object], int]] = [(iter((root,)), 1)]
    nodes = items = 0
    while pending:
        children, depth = pending[-1]
        try:
            node = next(children)
        except StopIteration:
            pending.pop()
            continue
        if max_items is not None:
            items += 1
            if items > max_items:
                raise SourceLimitError(
                    f"AST traversal exceeds {max_items} syntax and field visits"
                )
        if isinstance(node, (tuple, list)):
            if depth > MAX_AST_DEPTH:
                raise SourceLimitError(f"AST nesting exceeds {MAX_AST_DEPTH} levels")
            pending.append((iter(node), depth + 1))
        elif is_dataclass(node) and not isinstance(node, type):
            if depth > MAX_AST_DEPTH:
                raise SourceLimitError(f"AST nesting exceeds {MAX_AST_DEPTH} levels")
            nodes += 1
            if nodes > max_nodes:
                raise SourceLimitError(f"AST exceeds {max_nodes} nodes")
            yield node
            members = tuple(
                getattr(node, field.name)
                for field in fields(node)
                if field.name != "span"
            )
            # Chained clauses add lexical and runtime nesting despite their
            # flat representation on the comprehension node.
            extra_depth = (
                len(node.following)
                if isinstance(
                    node, (DictComprehension, ReservoirComprehension, SetComprehension)
                )
                else 0
            )
            pending.append((iter(members), depth + 1 + extra_depth))

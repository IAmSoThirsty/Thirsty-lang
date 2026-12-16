"""TOML configuration trees with bounded traversal and run-wide result costs."""

import json
import re
import tomllib
from collections.abc import Callable
from datetime import date, datetime, time
from io import StringIO
from typing import Any

from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution
from utf.thirsty_lang.json_schema import (
    JSON_INTEGER_DIGITS,
    JSON_MAX_DEPTH,
    JSON_MAX_NODES,
)
from utf.thirsty_lang.mutable_contracts import check_dictionary_size
from utf.thirsty_lang.text_tools import MAX_TEXT_BYTES, text_size, utf16_units

MODULE = "thirst::toml"
MAX_RESULT_UNITS = MAX_TEXT_BYTES + 2 * (JSON_MAX_NODES - 1)
_INTEGER_LIMIT = 10**JSON_INTEGER_DIGITS


def _scan(value: str) -> int:
    size = text_size(value)
    for _ in range(0, len(value), 256):
        checkpoint_execution(step=True)
    return size


def _measure(root: dict, *, writing: bool) -> tuple[int, int]:
    """Bound aliases by occurrence before serialization. Count table slots twice."""
    nodes = units = 0
    active: set[int] = set()
    remaining = MAX_TEXT_BYTES

    def spend(size: int) -> None:
        # Match the Node transport preflight even when a later field would
        # exhaust the run's step budget. Escaping costs are checked at emission.
        nonlocal remaining
        remaining -= size
        if remaining < 0:
            raise ValueError("TOML exceeds the UTF-8 byte limit")

    def text(value: str) -> None:
        nonlocal units
        if writing:
            spend(_scan(value))
        else:
            text_size(value)
        units += utf16_units(value)

    def visit(value: Any, depth: int) -> None:
        nonlocal nodes, units
        nodes += 1
        if depth > JSON_MAX_DEPTH or nodes > JSON_MAX_NODES:
            raise ValueError("TOML exceeds its depth or node limit")
        if writing:
            checkpoint_execution(step=True)
        elif nodes % 256 == 0:
            checkpoint_execution()
        if type(value) in (dict, list):
            if id(value) in active:
                raise ValueError("Cyclic TOML value")
            active.add(id(value))
            if type(value) is dict:
                check_dictionary_size(value)
                units += len(value) * 2
                for k, v in value.items():
                    if type(k) is not str:
                        raise TypeError("TOML keys must be strings")
                    text(k)
                    visit(v, depth + 1)
            else:
                units += len(value)
                for member in value:
                    visit(member, depth + 1)
            active.remove(id(value))
        elif type(value) is str:
            text(value)
        elif type(value) is int:
            if not -_INTEGER_LIMIT < value < _INTEGER_LIMIT:
                raise ValueError("TOML integer exceeds the digit limit")
            if writing:
                spend(len(str(value)))
        elif writing and type(value) not in (bool, float, date, time, datetime):
            raise TypeError("Unsupported TOML value")
        if not writing and units > MAX_RESULT_UNITS:
            raise ValueError("TOML exceeds the result limit")

    visit(root, 0)
    return units, nodes


def _guard_paths(s: str) -> None:
    """Stop oversized dotted keys before tomllib allocates implicit parent tables."""
    if s.count(".") < JSON_MAX_DEPTH:
        return
    dots = i = 0
    quote = ""
    while i < len(s):
        if i % 4096 == 0:
            checkpoint_execution()
        ch = s[i]
        if quote:
            if ch == "\\" and quote[0] == '"':
                i += 2
                continue
            if s.startswith(quote, i):
                i += len(quote)
                if len(quote) == 3:
                    # Up to two extra quotes can terminate a multiline value.
                    for _ in range(2):
                        if s.startswith(ch, i):
                            i += 1
                quote = ""
                continue
        elif ch in ("'", '"'):
            quote = ch * 3 if s.startswith(ch * 3, i) else ch
            i += len(quote)
            continue
        elif ch == "#":
            newline = s.find("\n", i)
            if newline < 0:
                break
            i = newline
            dots = 0
        elif ch in "\n=[]{},":
            dots = 0
        elif ch == ".":
            dots += 1
            if dots >= JSON_MAX_DEPTH:
                raise ValueError("TOML exceeds its depth limit")
        i += 1


def parse(s: str, *, parse_float: Callable[[str], Any] = float) -> dict:
    """Decode without including any rejected keys or input text in diagnostics."""
    _scan(s)
    _guard_paths(s)
    try:
        data = tomllib.loads(s, parse_float=parse_float)
    except (ValueError, OverflowError, RecursionError):
        raise ValueError("Invalid TOML document") from None
    units, nodes = _measure(data, writing=False)
    charge_sequence_result(units)
    for _ in range(nodes):
        checkpoint_execution(step=True)
    return data


def dump(data: dict) -> str:
    """Emit a checked document, accounting for repeated paths and escaped text."""
    if type(data) is not dict:
        raise TypeError("TOML document must be a mapping")
    _measure(data, writing=True)
    out = StringIO()
    remaining = MAX_TEXT_BYTES
    units = 0

    def emit(fragment: str) -> None:
        nonlocal remaining, units
        if len(fragment) > remaining:
            raise ValueError("TOML exceeds the UTF-8 byte limit")
        remaining -= text_size(fragment)
        if remaining < 0:
            raise ValueError("TOML exceeds the UTF-8 byte limit")
        units += utf16_units(fragment)
        out.write(fragment)

    def quoted(value: str) -> str:
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

    def key(value: str) -> str:
        return value if re.fullmatch(r"[A-Za-z0-9_-]+", value) else quoted(value)

    def scalar(value: Any) -> None:
        checkpoint_execution()
        if type(value) is str:
            emit(quoted(value))
        elif type(value) is bool:
            emit("true" if value else "false")
        elif type(value) in (float, int):
            emit(repr(value))
        elif type(value) in (datetime, date, time):
            literal = value.isoformat()
            from_calendar(type(value).__name__, literal)
            emit(literal)
        elif type(value) is list:
            emit("[")
            for index, member in enumerate(value):
                if index:
                    emit(", ")
                scalar(member)
            emit("]")
        elif type(value) is dict:
            emit("{ ")
            for index, (name, member) in enumerate(value.items()):
                if index:
                    emit(", ")
                emit(key(name))
                emit(" = ")
                scalar(member)
            emit(" }")
        else:
            raise TypeError("Unsupported TOML value")

    def line() -> None:
        if out.tell():
            emit("\n")

    def table(value: dict, path: tuple[str, ...]) -> None:
        checkpoint_execution()
        if path:
            line()
            emit("[")
            for index, part in enumerate(path):
                if index:
                    emit(".")
                emit(part)
            emit("]")
        for name, item in value.items():
            if type(item) is not dict:
                line()
                emit(key(name))
                emit(" = ")
                scalar(item)
        for name, item in value.items():
            if type(item) is dict:
                table(item, (*path, key(name)))

    table(data, ())
    charge_sequence_result(units)
    return out.getvalue()


def calendar_wire(value: date | time) -> list[str]:
    """Preserve the literal offset for output. Compare aware times by instant."""
    iso = value.isoformat()
    comparison = iso
    if type(value) is datetime and (offset := value.utcoffset()) is not None:
        seconds = (
            value.toordinal() * 86400
            + value.hour * 3600
            + value.minute * 60
            + value.second
        )
        comparison = str(
            (seconds - int(offset.total_seconds())) * 1_000_000 + value.microsecond
        )
    return [iso, repr(value), comparison]


def from_calendar(tag: str, value: str) -> date | time:
    if len(value) <= 40:
        result: date | time
        if tag == "date":
            result = date.fromisoformat(value)
        elif tag == "time":
            result = time.fromisoformat(value)
        elif tag == "datetime":
            result = datetime.fromisoformat(value)
        else:
            raise ValueError("Invalid TOML calendar tag")
        if (
            result.isoformat() == value
            and (
                tag == "date"
                or re.fullmatch(
                    r"(?:\d{4}-\d{2}-\d{2}T)?\d{2}:\d{2}:\d{2}(?:\.\d{6})?(?:[+-]\d{2}:\d{2})?",
                    value,
                )
            )
            and (type(result) is not time or result.tzinfo is None)
        ):
            return result
    raise ValueError("Invalid TOML calendar value")

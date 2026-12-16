"""Measure a bounded JSON snapshot before allocating its escaped output."""

import json
import math

from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution
from utf.thirsty_lang.json_schema import (
    JSON_INTEGER_DIGITS,
    JSON_MAX_DEPTH,
    JSON_MAX_NODES,
    JSON_TEXT_LIMIT,
)
from utf.thirsty_lang.text_tools import utf16_units

_INTEGER_LIMIT = 10**JSON_INTEGER_DIGITS


class JsonOutputTooLarge(ValueError):
    def __init__(self) -> None:
        super().__init__("JSON text exceeds the 1 MiB limit")


def _quoted_width(text: str, *, ascii_only: bool = True) -> int:
    """Count UTF-16 output units, including JSON escapes and surrogate pairs."""
    width = 2
    for index, char in enumerate(text):
        if index % 256 == 0:
            checkpoint_execution(step=True)
        code = ord(char)
        if char in '"\\\b\f\n\r\t':
            width += 2
        elif 32 <= code <= 126:
            width += 1
        elif 0xD800 <= code <= 0xDFFF:
            raise ValueError("JSON contains an invalid Unicode scalar")
        elif not ascii_only and code >= 32:
            width += 1 if code <= 0xFFFF else 2
        else:
            width += 6 if code <= 0xFFFF else 12
    return width


def stringify(value: object) -> str:
    """Serialize the portable ASCII JSON representation."""
    return _stringify(value, yaml=False)


def stringify_yaml(value: object) -> str:
    """Preserve the YAML subset's Unicode JSON spelling and list-only arrays."""
    return _stringify(value, yaml=True)


def _stringify(value: object, *, yaml: bool) -> str:
    """Bound repeated aliases by their expanded size and reject active cycles."""
    remaining = JSON_MAX_NODES
    units = 0
    extra_bytes = 0
    active: set[int] = set()

    # Match the Node traversal before the broker checks exact escaped width.
    # This lower bound also caps repeated strings and large integer aliases.
    content_left = JSON_TEXT_LIMIT

    def measure_text(text: str) -> int:
        nonlocal content_left, extra_bytes
        if len(text) > content_left:
            raise JsonOutputTooLarge()
        text_units = utf16_units(text)
        content_left -= text_units
        if content_left < 0:
            raise JsonOutputTooLarge()
        width = _quoted_width(text, ascii_only=not yaml)
        if yaml:
            # Control escapes are ASCII. Only literal non-ASCII text can
            # consume more bytes than UTF-16 units in the resulting document.
            extra_bytes += len(text.encode("utf8")) - text_units
        return width

    def snapshot(item: object, depth: int) -> object:
        nonlocal remaining, units, content_left
        remaining -= 1
        if remaining < 0 or depth > JSON_MAX_DEPTH:
            raise ValueError("JSON value exceeds its depth or node limit")
        checkpoint_execution(step=True)
        if item is None:
            units += 4
        elif type(item) is bool:
            units += 4 if item else 5
        elif type(item) is str:
            units += measure_text(item)
        elif type(item) is int:
            if not -_INTEGER_LIMIT < item < _INTEGER_LIMIT:
                raise ValueError(f"JSON integer exceeds {JSON_INTEGER_DIGITS} digits")
            digits = len(str(item))
            content_left -= digits
            if content_left < 0:
                raise JsonOutputTooLarge()
            units += digits
        elif type(item) is float:
            if not math.isfinite(item):
                raise ValueError("JSON numbers must be finite")
            units += len(repr(item))
        elif yaml and type(item) is tuple:
            raise TypeError("Unsupported YAML tuple")
        elif type(item) in (list, tuple, dict):
            identity = id(item)
            if identity in active:
                raise ValueError("Cyclic JSON values are unsupported")
            active.add(identity)
            try:
                units += 2  # Brackets or braces.
                if type(item) is dict:
                    mapping: dict[str, object] = {}
                    for key, member in item.items():
                        if type(key) is not str:
                            raise TypeError("JSON object keys must be strings")
                        units += (2 if mapping else 0) + measure_text(key) + 2
                        mapping[key] = snapshot(member, depth + 1)
                    return mapping
                assert isinstance(item, (list, tuple))
                elements: list[object] = []
                for member in item:
                    if elements:
                        units += 2
                    elements.append(snapshot(member, depth + 1))
                return elements
            finally:
                active.remove(identity)
        else:
            raise TypeError("Expected a JSON value")
        return item

    frozen = snapshot(value, 0)
    if units + extra_bytes > JSON_TEXT_LIMIT:
        raise JsonOutputTooLarge()
    charge_sequence_result(units)
    result = json.dumps(
        frozen, ensure_ascii=not yaml, allow_nan=False, separators=(", ", ": ")
    )
    if (utf16_units(result) if yaml else len(result)) != units:
        raise RuntimeError("JSON output size mismatch")
    return result

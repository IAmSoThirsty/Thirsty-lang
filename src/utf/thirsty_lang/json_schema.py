"""Bounded structural validation for decoded JSON documents."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import cast

from utf.thirsty_lang.text_tools import text_size

JSON_TEXT_LIMIT = 1_048_576
JSON_INTEGER_DIGITS = 4_300
_JSON_INTEGER_LIMIT = 10**JSON_INTEGER_DIGITS
_MAX_SCHEMA_BYTES = 65_536
_TYPES = {
    "null": (type(None),),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
}
_BOUNDS = {
    dict: ("minProperties", "maxProperties"),
    list: ("minItems", "maxItems"),
    str: ("minLength", "maxLength"),
    int: ("minimum", "maximum"),
    float: ("minimum", "maximum"),
}
_KEYWORDS = {
    "object": ("properties", "required", "additionalProperties", *_BOUNDS[dict]),
    "array": ("items", *_BOUNDS[list]),
    "string": _BOUNDS[str],
    "integer": _BOUNDS[int],
    "number": _BOUNDS[float],
}


def _check_document(value: object, *, schema: bool) -> None:
    label = "JSON schema" if schema else "JSON document"
    remaining, max_depth = (4_096, 32) if schema else (100_000, 64)

    def visit(item: object, depth: int) -> None:
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > max_depth:
            raise ValueError(f"{label} exceeds its depth or node limit")
        if type(item) is dict:
            for key, member in item.items():
                text_size(key)
                visit(member, depth + 1)
        elif type(item) is list:
            for member in item:
                visit(member, depth + 1)
        elif type(item) is str:
            text_size(item)
        elif (
            type(item) is int and not -_JSON_INTEGER_LIMIT < item < _JSON_INTEGER_LIMIT
        ):
            raise ValueError(f"{label} integer exceeds {JSON_INTEGER_DIGITS} digits")

    visit(value, 0)


def _parse_document(
    text: str, parse: Callable[[str], object], *, schema: bool
) -> object:
    label = "JSON schema" if schema else "JSON document"
    if text_size(text) > (_MAX_SCHEMA_BYTES if schema else JSON_TEXT_LIMIT):
        raise ValueError(f"{label} exceeds its byte limit")
    try:
        value = parse(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid {label} at line {error.lineno}, column {error.colno}"
        ) from error
    except (ValueError, RecursionError) as error:
        raise ValueError(f"Invalid {label}") from error
    _check_document(value, schema=schema)
    return value


def _check_schema(schema: object) -> None:
    if type(schema) is bool:
        return
    if type(schema) is not dict:
        raise ValueError("JSON schema must be a Boolean or a typed object")

    declared = schema.get("type")
    kinds = [declared] if type(declared) is str else declared
    if (
        type(kinds) is not list
        or not kinds
        or len(kinds) > len(_TYPES)
        or any(type(kind) is not str or kind not in _TYPES for kind in kinds)
        or len(set(kinds)) != len(kinds)
    ):
        raise ValueError("JSON schema requires distinct, supported types")
    allowed = {"type"}
    for kind in kinds:
        allowed.update(_KEYWORDS.get(kind, ()))
    if schema.keys() - allowed:
        raise ValueError("JSON schema contains an unsupported or inapplicable keyword")

    properties = schema.get("properties", {})
    if type(properties) is not dict:
        raise ValueError("JSON schema properties must be an object")
    for child in properties.values():
        _check_schema(child)

    required = schema.get("required", [])
    if (
        type(required) is not list
        or any(type(key) is not str for key in required)
        or len(set(required)) != len(required)
    ):
        raise ValueError("JSON schema required must list unique strings")
    for key in ("additionalProperties", "items"):
        if key in schema:
            _check_schema(schema[key])

    for kind in (dict, list, str, int):
        low, high = _BOUNDS[kind]
        for key in (low, high):
            if key not in schema:
                continue
            value = schema[key]
            if kind is int:
                valid = type(value) in (int, float)
            else:
                valid = type(value) is int and value >= 0
            if not valid:
                raise ValueError(f"Invalid JSON schema bound: {key}")
        if low in schema and high in schema and schema[low] > schema[high]:
            raise ValueError(f"Invalid JSON schema range: {low} exceeds {high}")


def _mismatch(path: tuple[str, ...], rule: str) -> ValueError:
    if not path:
        return ValueError(f"JSON schema mismatch at the root ({rule})")
    escaped = "/".join(part[:48].replace("~", "~0").replace("/", "~1") for part in path)
    pointer = json.dumps("/" + escaped, ensure_ascii=True)
    return ValueError(f"JSON schema mismatch at {pointer} ({rule})")


def _validate(value: object, schema: object, path: tuple[str, ...] = ()) -> None:
    if schema is True:
        return
    if schema is False:
        raise _mismatch(path, "rejected by schema")
    rules = cast(dict, schema)  # Checked in the separate schema pass.
    declared = rules["type"]
    kinds = [declared] if type(declared) is str else declared
    actual = type(value)
    if not any(actual in _TYPES[kind] for kind in kinds):
        raise _mismatch(path, "type")

    bounds = _BOUNDS.get(actual)
    if bounds is not None:
        low, high = bounds
        size = (
            len(value)
            if isinstance(value, (dict, list, str))
            else cast(int | float, value)
        )
        if low in rules and size < rules[low]:
            raise _mismatch(path, low)
        if high in rules and size > rules[high]:
            raise _mismatch(path, high)

    if type(value) is dict:
        properties = rules.get("properties", {})
        extra = rules.get("additionalProperties", True)
        for key in rules.get("required", ()):
            if key not in value:
                raise _mismatch((*path, key), "required")
        for key, item in value.items():
            if key in properties:
                _validate(item, properties[key], (*path, key))
            elif extra is False:
                raise _mismatch(path, "additionalProperties")
            elif extra is not True:
                # Data-controlled names do not appear in diagnostics.
                _validate(item, extra, (*path, "*"))
    elif type(value) is list and "items" in rules:
        for index, item in enumerate(value):
            _validate(item, rules["items"], (*path, str(index)))


def parse_checked_json(
    text: str, schema_text: str, parse: Callable[[str], object]
) -> object:
    """Return the complete document only after it satisfies the schema."""
    schema = _parse_document(schema_text, parse, schema=True)
    _check_schema(schema)
    document = _parse_document(text, parse, schema=False)
    _validate(document, schema)
    return document

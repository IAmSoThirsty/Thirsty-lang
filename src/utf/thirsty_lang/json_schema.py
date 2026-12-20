"""Bounded structural validation for decoded JSON documents."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter
from typing import cast
from urllib.parse import unquote_to_bytes

from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution
from utf.thirsty_lang.text_tools import text_size, utf16_units

JSON_TEXT_LIMIT = 1_048_576
JSON_MAX_NODES = 100_000
JSON_MAX_DEPTH = 64
# Each member may add at most a key slot and a value slot to decoded text.
JSON_MAX_RESULT_UNITS = JSON_TEXT_LIMIT + 2 * (JSON_MAX_NODES - 1)
JSON_INTEGER_DIGITS = 4_300
_JSON_INTEGER_LIMIT = 10**JSON_INTEGER_DIGITS
_MAX_SCHEMA_BYTES = 65_536
_MAX_VALIDATION_DEPTH = 192
_MAX_VALIDATION_STEPS = 200_000
_LOGICAL_ARRAYS = ("allOf", "anyOf", "oneOf")
_APPLICATORS = frozenset((*_LOGICAL_ARRAYS, "not", "$ref", "const", "enum"))
_PERCENT_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")
_POINTER_ESCAPE = re.compile(r"~(?![01])")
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
    "array": (
        "prefixItems",
        "items",
        "uniqueItems",
        "contains",
        "minContains",
        "maxContains",
        *_BOUNDS[list],
    ),
    "string": _BOUNDS[str],
    "integer": _BOUNDS[int],
    "number": _BOUNDS[float],
}


def _check_document(value: object, *, schema: bool) -> tuple[int, int]:
    """Validate the bounded tree and count its result units and value nodes."""
    label = "JSON schema" if schema else "JSON document"
    max_nodes, max_depth = (4_096, 32) if schema else (JSON_MAX_NODES, JSON_MAX_DEPTH)
    nodes = units = 0

    def visit(item: object, depth: int) -> None:
        nonlocal nodes, units
        nodes += 1
        if nodes % 256 == 0:
            checkpoint_execution()
        if nodes > max_nodes or depth > max_depth:
            raise ValueError(f"{label} exceeds its depth or node limit")
        if type(item) is dict:
            units += 2 * len(item)
            for key, member in item.items():
                text_size(key)
                units += utf16_units(key)
                visit(member, depth + 1)
        elif type(item) is list:
            units += len(item)
            for member in item:
                visit(member, depth + 1)
        elif type(item) is str:
            text_size(item)
            units += utf16_units(item)
        elif (
            type(item) is int and not -_JSON_INTEGER_LIMIT < item < _JSON_INTEGER_LIMIT
        ):
            raise ValueError(f"{label} integer exceeds {JSON_INTEGER_DIGITS} digits")

    visit(value, 0)
    return units, nodes


def _charge_document(units: int, nodes: int) -> None:
    charge_sequence_result(units)
    for _ in range(nodes):
        checkpoint_execution(step=True)


def _scan_input(text: str) -> None:
    text_size(text)
    for _ in range(0, len(text), 256):
        checkpoint_execution(step=True)


def parse_json(text: str, parse: Callable[[str], object]) -> object:
    _scan_input(text)
    try:
        document = parse(text)
    except RecursionError as error:
        raise ValueError("JSON document exceeds its depth limit") from error
    _charge_document(*_check_document(document, schema=False))
    return document


def _parse_document(
    text: str, parse: Callable[[str], object], *, schema: bool
) -> tuple[object, tuple[int, int]]:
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
    return value, _check_document(value, schema=schema)


def _resolve_reference(reference: object, definitions: dict) -> object:
    if type(reference) is not str or not reference.startswith("#"):
        raise ValueError("JSON schema references must be local definition pointers")
    fragment = reference[1:]
    if _PERCENT_ESCAPE.search(fragment):
        raise ValueError("Invalid JSON schema reference escape")
    try:
        parts = unquote_to_bytes(fragment).decode("utf-8").split("/")
    except UnicodeDecodeError as error:
        raise ValueError("Invalid JSON schema reference encoding") from error
    if len(parts) != 3 or parts[:2] != ["", "$defs"]:
        raise ValueError("JSON schema references must point to a root definition")
    token = parts[2]
    if _POINTER_ESCAPE.search(token):
        raise ValueError("Invalid JSON schema reference escape")
    name = token.replace("~1", "/").replace("~0", "~")
    if name not in definitions:
        raise ValueError("Unknown JSON schema definition")
    return definitions[name]


class _Validation:
    """One bounded comparison budget per parse, shared by every alternative."""

    def __init__(self, spellings: dict[int, str]) -> None:
        self.spellings = spellings
        self.remaining = _MAX_VALIDATION_STEPS
        self.constants: dict[int, object] = {}
        self.choices: dict[int, set[object]] = {}

    def spend(self, depth: int, units: int = 1) -> None:
        before = self.remaining
        self.remaining -= units
        if self.remaining < 0 or depth > _MAX_VALIDATION_DEPTH:
            raise ValueError("JSON schema validation exceeds its depth or work limit")
        if (before - 1) // 256 != (self.remaining - 1) // 256:
            checkpoint_execution()

    def key(self, item: object, depth: int = 0) -> object:
        """Keys represent JSON values. No case folding or Unicode normalization."""
        self.spend(depth)
        if type(item) is dict:
            return (
                "object",
                frozenset(
                    (self.key(k, depth + 1), self.key(v, depth + 1))
                    for k, v in item.items()
                ),
            )
        if type(item) is list:
            return ("array", tuple(self.key(v, depth + 1) for v in item))
        if type(item) is str:
            self.spend(depth, len(item) // 256)
            return item
        if type(item) in (int, float):
            # Comparing binary floats could accept a different version or value.
            # Use source digits without context rounding or expanding an exponent.
            raw = self.spellings.get(id(item))
            if raw is None:
                raw = str(item)
            self.spend(depth, len(raw) // 256)
            try:
                number = Decimal(raw)
            except InvalidOperation:
                raise ValueError("Invalid JSON literal number") from None
            if not number.is_finite():
                raise ValueError("Invalid JSON literal number")
            if type(item) is float and number != Decimal(str(item)):
                raise ValueError("JSON literal comparison would lose precision")
            if not number:
                return ("number", "0")
            mantissa, exponent = format(number, "e").split("e")
            return ("number", mantissa.rstrip("0").rstrip("."), exponent)
        # All numeric keys are tagged, so neither Boolean can match an integer.
        return item

    def compile_literals(self, node: dict) -> None:
        if "const" in node:
            self.constants[id(node)] = self.key(node["const"])
        if "enum" in node:
            values = node["enum"]
            if type(values) is not list or not values:
                raise ValueError("JSON schema enum requires a nonempty array")
            choices = {self.key(v) for v in values}
            if len(choices) != len(values):
                raise ValueError("JSON schema enum requires distinct values")
            self.choices[id(node)] = choices


def _check_schema(root: object, validation: _Validation) -> dict[int, object]:
    definitions = root.get("$defs", {}) if type(root) is dict else {}
    if type(definitions) is not dict:
        raise ValueError("JSON schema $defs must be an object")
    references: dict[int, object] = {}
    same_instance: dict[int, tuple[int, ...]] = {}

    def visit(node: object, *, is_root: bool = False) -> None:
        if type(node) is bool:
            return
        if type(node) is not dict:
            raise ValueError(
                "JSON schema must be a Boolean or a typed/applicator object"
            )
        if "type" not in node and not _APPLICATORS.intersection(node):
            raise ValueError(
                "JSON schema requires a type, literal constraint or applicator"
            )
        allowed = set(_APPLICATORS)
        if is_root:
            allowed.add("$defs")
        if "type" in node:
            declared = node["type"]
            kinds = [declared] if type(declared) is str else declared
            if (
                type(kinds) is not list
                or not kinds
                or len(kinds) > len(_TYPES)
                or any(type(kind) is not str or kind not in _TYPES for kind in kinds)
                or len(set(kinds)) != len(kinds)
            ):
                raise ValueError("JSON schema requires distinct, supported types")
            allowed.add("type")
            for kind in kinds:
                allowed.update(_KEYWORDS.get(kind, ()))
        if node.keys() - allowed:
            raise ValueError(
                "JSON schema contains an unsupported or inapplicable keyword"
            )

        validation.compile_literals(node)
        _check_structural_keywords(node, visit)
        edges: list[int] = []
        if "$ref" in node:
            target = _resolve_reference(node["$ref"], definitions)
            references[id(node)] = target
            edges.append(id(target))
        for key in _LOGICAL_ARRAYS:
            if key in node:
                children = node[key]
                if type(children) is not list or not children:
                    raise ValueError(f"JSON schema {key} requires a nonempty array")
                for child in children:
                    visit(child)
                    edges.append(id(child))
        if "not" in node:
            child = node["not"]
            visit(child)
            edges.append(id(child))
        same_instance[id(node)] = tuple(edges)

    visit(root, is_root=True)
    for schema in definitions.values():
        visit(schema)
    # Only in-place applicators create graph edges. Structural descent through
    # properties or array elements can reach a definition on a smaller input.
    try:
        TopologicalSorter(same_instance).prepare()
    except CycleError:
        raise ValueError(
            "JSON schema contains a same-instance reference cycle"
        ) from None
    return references


def _check_structural_keywords(schema: dict, visit: Callable[[object], None]) -> None:
    properties = schema.get("properties", {})
    if type(properties) is not dict:
        raise ValueError("JSON schema properties must be an object")
    for child in properties.values():
        visit(child)

    required = schema.get("required", [])
    if (
        type(required) is not list
        or any(type(key) is not str for key in required)
        or len(set(required)) != len(required)
    ):
        raise ValueError("JSON schema required must list unique strings")
    if "prefixItems" in schema:
        prefix = schema["prefixItems"]
        if type(prefix) is not list or not prefix:
            raise ValueError("JSON schema prefixItems requires a nonempty array")
        for child in prefix:
            visit(child)
    if "uniqueItems" in schema and type(schema["uniqueItems"]) is not bool:
        raise ValueError("JSON schema uniqueItems requires a Boolean")
    for bound in ("minContains", "maxContains"):
        if bound in schema:
            if "contains" not in schema:
                raise ValueError(f"JSON schema {bound} requires contains")
            if type(schema[bound]) is not int or schema[bound] < 0:
                raise ValueError(f"Invalid JSON schema bound: {bound}")
    if "maxContains" in schema and schema.get("minContains", 1) > schema["maxContains"]:
        raise ValueError("Invalid JSON schema range: minContains exceeds maxContains")

    for key in ("additionalProperties", "items", "contains"):
        if key in schema:
            visit(schema[key])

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


class _SchemaMismatch(ValueError):
    def __init__(self, path: tuple[str, ...], rule: str):
        super().__init__(rule)
        self.path = path
        self.rule = rule

    def __str__(self) -> str:
        if not self.path:
            return f"JSON schema mismatch at the root ({self.rule})"
        escaped = "/".join(
            part[:48].replace("~", "~0").replace("/", "~1") for part in self.path
        )
        pointer = json.dumps("/" + escaped, ensure_ascii=True)
        return f"JSON schema mismatch at {pointer} ({self.rule})"


def _validate(
    value: object,
    schema: object,
    references: dict[int, object],
    validation: _Validation,
) -> None:
    def visit(value: object, schema: object, path: tuple[str, ...], depth: int) -> None:
        validation.spend(depth)
        if schema is True:
            return
        if schema is False:
            raise _SchemaMismatch(path, "rejected by schema")
        rules = cast(dict, schema)

        def matches(child: object) -> bool:
            try:
                visit(value, child, path, depth + 1)
            except _SchemaMismatch:
                return False
            return True

        if "type" in rules:
            _validate_structure(value, rules, path, depth, visit, validation)
        if "const" in rules or "enum" in rules:
            key = validation.key(value, depth)
            if "const" in rules and key != validation.constants[id(rules)]:
                raise _SchemaMismatch(path, "const")
            if "enum" in rules and key not in validation.choices[id(rules)]:
                raise _SchemaMismatch(path, "enum")
        if "$ref" in rules:
            visit(value, references[id(rules)], path, depth + 1)
        for child in rules.get("allOf", ()):
            visit(value, child, path, depth + 1)
        if "anyOf" in rules and not any(matches(child) for child in rules["anyOf"]):
            raise _SchemaMismatch(path, "anyOf")
        if "oneOf" in rules:
            candidates = iter(rules["oneOf"])
            if not any(matches(child) for child in candidates) or any(
                matches(child) for child in candidates
            ):
                raise _SchemaMismatch(path, "oneOf")
        if "not" in rules and matches(rules["not"]):
            raise _SchemaMismatch(path, "not")

    visit(value, schema, (), 0)


def _validate_structure(
    value: object,
    rules: dict,
    path: tuple[str, ...],
    depth: int,
    visit: Callable[[object, object, tuple[str, ...], int], None],
    validation: _Validation,
) -> None:
    declared = rules["type"]
    kinds = [declared] if type(declared) is str else declared
    actual = type(value)
    if not any(actual in _TYPES[kind] for kind in kinds):
        raise _SchemaMismatch(path, "type")

    bounds = _BOUNDS.get(actual)
    if bounds is not None:
        low, high = bounds
        size = (
            len(value)
            if isinstance(value, (dict, list, str))
            else cast(int | float, value)
        )
        if low in rules and size < rules[low]:
            raise _SchemaMismatch(path, low)
        if high in rules and size > rules[high]:
            raise _SchemaMismatch(path, high)

    if type(value) is dict:
        properties = rules.get("properties", {})
        extra = rules.get("additionalProperties", True)
        for key in rules.get("required", ()):
            validation.spend(depth, 1 + len(key) // 256)
            if key not in value:
                raise _SchemaMismatch((*path, key), "required")
        if not properties and extra is True:
            return
        for key, item in value.items():
            # A repeated reference can rescan every key without visiting a
            # child schema, including when all properties are optional.
            validation.spend(depth, 1 + len(key) // 256)
            if key in properties:
                visit(item, properties[key], (*path, key), depth + 1)
            elif extra is False:
                raise _SchemaMismatch(path, "additionalProperties")
            elif extra is not True:
                # Data-controlled names do not appear in diagnostics.
                visit(item, extra, (*path, "*"), depth + 1)
    elif type(value) is list:
        _validate_array(value, rules, path, depth + 1, visit, validation)


def _validate_array(
    values: list,
    rules: dict,
    path: tuple[str, ...],
    element_depth: int,
    visit: Callable[[object, object, tuple[str, ...], int], None],
    validation: _Validation,
) -> None:
    prefix = rules.get("prefixItems", ())
    for index in range(min(len(prefix), len(values))):
        visit(values[index], prefix[index], (*path, str(index)), element_depth)
    if "items" in rules:
        for index in range(len(prefix), len(values)):
            visit(values[index], rules["items"], (*path, str(index)), element_depth)

    if rules.get("uniqueItems", False):
        seen: set[object] = set()
        for index, item in enumerate(values):
            key = validation.key(item, element_depth)
            if key in seen:
                raise _SchemaMismatch((*path, str(index)), "uniqueItems")
            seen.add(key)

    if "contains" in rules:
        # Count the prefix too. A failed bound or precision check must escape
        # even when earlier elements have already met the minimum.
        matches = 0
        for index, item in enumerate(values):
            try:
                visit(item, rules["contains"], (*path, str(index)), element_depth)
            except _SchemaMismatch:
                continue
            matches += 1
        if matches < rules.get("minContains", 1):
            rule = "minContains" if "minContains" in rules else "contains"
            raise _SchemaMismatch(path, rule)
        if "maxContains" in rules and matches > rules["maxContains"]:
            raise _SchemaMismatch(path, "maxContains")


def parse_checked_json(
    text: str,
    schema_text: str,
    parse: Callable[[str], object],
    *,
    spellings: dict[int, str] | None = None,
) -> object:
    """Return the complete document only after it satisfies the schema."""
    _scan_input(text)
    _scan_input(schema_text)
    schema, _ = _parse_document(schema_text, parse, schema=True)
    validation = _Validation(spellings if spellings is not None else {})
    references = _check_schema(schema, validation)
    document, costs = _parse_document(text, parse, schema=False)
    _validate(document, schema, references, validation)
    _charge_document(*costs)
    return document

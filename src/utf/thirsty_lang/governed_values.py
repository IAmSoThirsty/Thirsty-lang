"""Bounded, owned JSON projections of values entering governed calls.

The native profile identifies declarations within a live interpreter session;
it is not a portable code signature or an operating-system security boundary.
"""

import math
import weakref
from dataclasses import dataclass, field
from hashlib import sha256
from threading import RLock
from typing import Any, cast
from uuid import uuid4

from utf.tarl.context import (
    ContextResolutionError,
    compose_context_layers,
    prepare_context,
)
from utf.thirsty_lang.enum_values import EnumValue, GuestEnum
from utf.thirsty_lang.lexer import is_identifier_spelling
from utf.thirsty_lang.range_value import RangeValue
from utf.thirsty_lang.result_value import ResultValue

NATIVE_MARKER = "__thirsty_native__"
NATIVE_PROFILE = "thirsty.native-value.v1"
MAX_DEPTH = 32
MAX_NODES = 10_000
MAX_UTF8_BYTES = 1_048_576
MAX_BINARY_BYTES = 1_048_576
MAX_INTEGER_BITS = 4096
BINARY_FIELDS = frozenset({"byte_length", "sha256"})
TUPLE_FIELDS = frozenset({"items"})
ENUM_PAYLOAD_FIELDS = frozenset({"variant", "field_names", "fields"})


class GovernedValueError(ValueError):
    """A value cannot be represented by the governed native-value profile."""


def validate_enum_payload(value: dict[str, Any]) -> None:
    names = value.get("field_names")
    fields = value.get("fields")
    if (
        value.keys() != ENUM_PAYLOAD_FIELDS | {NATIVE_MARKER}
        or not is_identifier_spelling(value.get("variant"))
        or type(names) is not list
        or type(fields) is not dict
        or len(names) > MAX_NODES
        or any(not is_identifier_spelling(name) for name in names)
        or len(names) != len(set(names))
        or set(names) != fields.keys()
    ):
        raise GovernedValueError("invalid governed enum payload fields")


def validate_normalized_native_values(context: dict[str, Any]) -> None:
    """Preserve exact native fields after dotted-path merging."""
    pending: list[Any] = [context]
    while pending:
        item = pending.pop()
        if type(item) is dict:
            marker = item.get(NATIVE_MARKER)
            kind = marker.get("kind") if type(marker) is dict else None
            if kind == "bytes":
                if item.keys() != BINARY_FIELDS | {NATIVE_MARKER}:
                    raise GovernedValueError("unexpected field in governed Bytes")
            else:
                if kind == "tuple" and item.keys() != TUPLE_FIELDS | {NATIVE_MARKER}:
                    raise GovernedValueError("unexpected field in governed Tuple")
                if kind == "enum_payload":
                    validate_enum_payload(item)
                pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)


def governed_call_context(
    name: str, arguments: dict[str, Any], authority: dict[str, Any]
) -> dict[str, Any]:
    """Compose a call policy context with exact collision checks."""
    return compose_context_layers(
        ("function arguments", arguments),
        ("verified authority", authority),
        ("governed action", {"action": name}),
    )


@dataclass(frozen=True, eq=False)
class _NativeIdentity:
    registry: "NativeValueRegistry"
    key: Any
    declaration_id: str
    kind: str
    name: str
    fields: tuple[str, ...]


class NativeValueRegistry:
    """Runtime-owned declaration identities, shared with imported modules."""

    def __init__(self) -> None:
        self.scope_id = uuid4().hex
        self._entries: dict[int, _NativeIdentity] = {}
        self._next_id = 0
        self._lock = RLock()

    def register(
        self, key: Any, kind: str, name: str, fields: tuple[str, ...] = ()
    ) -> _NativeIdentity:
        address = id(key)
        with self._lock:
            previous = self._entries.get(address)
            if previous is not None and previous.key() is key:
                if (previous.kind, previous.name, previous.fields) != (
                    kind,
                    name,
                    fields,
                ):
                    raise GovernedValueError(
                        "native declaration changed after registration"
                    )
                return previous
            self._next_id += 1

            def discard(reference: Any) -> None:
                with self._lock:
                    current = self._entries.get(address)
                    if current is not None and current.key is reference:
                        del self._entries[address]

            identity = _NativeIdentity(
                self, weakref.ref(key, discard), str(self._next_id), kind, name, fields
            )
            self._entries[address] = identity
            return identity

    def contains(self, identity: _NativeIdentity, key: Any) -> bool:
        with self._lock:
            return (
                identity.key() is key
                and self._entries.get(id(key)) is identity
                and identity.registry is self
            )


def is_registered_enum_member(value: object) -> bool:
    """Accept only declared guest members. Payloads are identity keys, never traversed."""
    if type(value) is EnumValue:
        identity = value.native_identity
        if (
            type(identity) is not _NativeIdentity
            or identity.kind != "enum_payload"
            or not identity.registry.contains(identity, value.layout)
            or type(value.variant) is not str
            or type(value.items) is not tuple
        ):
            return False
        fields = value.layout.fields.get(value.variant)
        return fields is not None and len(fields) == len(value.items)
    kind = type(value)
    if not issubclass(kind, GuestEnum):
        return False
    registration = type.__getattribute__(kind, "__dict__").get(
        "_thirsty_native_identity"
    )
    if (
        type(registration) is not _NativeIdentity
        or registration.kind != "enum"
        or not registration.registry.contains(registration, kind)
    ):
        return False
    variant = object.__getattribute__(value, "_name_")
    members = type.__getattribute__(kind, "_member_map_")
    return type(variant) is str and members.get(variant) is value


@dataclass(frozen=True)
class GovernedCheckpoint:
    """Local comparison data only. Keep keys and alias positions out of proofs."""

    context_hash: str
    layout: tuple[int | str, ...] = field(repr=False)


def governed_checkpoint(context: dict[str, Any]) -> GovernedCheckpoint:
    """Bind value, insertion order and sharing in the same bounded traversal."""
    layout: list[int | str] = []
    projected = _project_governed_context(context, layout)
    return GovernedCheckpoint(
        prepare_context(projected).original_context_hash, tuple(layout)
    )


def project_governed_context(context: dict[str, Any]) -> dict[str, Any]:
    """Copy exact JSON values and runtime native values, without host hooks."""
    return _project_governed_context(context, None)


def _project_governed_context(
    context: dict[str, Any], layout: list[int | str] | None
) -> dict[str, Any]:
    """Project a call and optionally record container structure for rechecks.

    Object keys count as nodes. The UTF-8 budget counts strings and keys,
    including generated metadata, rather than JSON punctuation. Depth starts
    at zero and includes the native envelope. Repeated aliases count again.
    """
    # Local import avoids an interpreter/module initialization cycle.
    from utf.thirsty_lang.interpreter import FountainInstance, StructInstance

    if type(context) is not dict:
        raise GovernedValueError("governed context must be an exact dict")
    nodes = 0
    utf8_bytes = 0
    binary_bytes_left = MAX_BINARY_BYTES
    has_exact_native_fields = False
    has_dotted_key = False
    active: set[int] = set()
    # Keep references alive only for this traversal so addresses cannot be
    # recycled. Only the first-visit numbers survive in the checkpoint.
    seen: dict[int, tuple[int, Any]] = {}

    def node() -> None:
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES:
            raise GovernedValueError("governed value exceeds node budget")

    def string(value: str) -> str:
        nonlocal utf8_bytes
        # Bound the allocation before encoding; every code point uses >=1 byte.
        if len(value) > MAX_UTF8_BYTES - utf8_bytes:
            raise GovernedValueError("governed value exceeds UTF-8 budget")
        try:
            utf8_bytes += len(value.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise GovernedValueError("governed value contains invalid Unicode") from exc
        if utf8_bytes > MAX_UTF8_BYTES:
            raise GovernedValueError("governed value exceeds UTF-8 budget")
        return value

    def object_key(value: Any, *, generated: bool = False) -> str:
        nonlocal has_dotted_key
        node()
        if type(value) is not str:
            raise GovernedValueError("governed object keys must be exact strings")
        string(value)
        if not generated and NATIVE_MARKER in value.split("."):
            raise GovernedValueError("reserved native metadata key in governed value")
        has_dotted_key |= "." in value
        return value

    def walk(value: Any, depth: int, *, synthetic: bool = False) -> Any:
        nonlocal binary_bytes_left, has_exact_native_fields
        if depth > MAX_DEPTH:
            raise GovernedValueError("governed value exceeds depth budget")
        node()
        value_type = type(value)
        if value is None or value_type is bool:
            return value
        if value_type is int:
            if value.bit_length() > MAX_INTEGER_BITS:
                raise GovernedValueError("governed integer exceeds bit budget")
            return value
        if value_type is float:
            if not math.isfinite(value):
                raise GovernedValueError("governed floats must be finite")
            return value
        if value_type is str:
            return string(value)
        if value_type is bytes:
            has_exact_native_fields = True
            size = len(value)
            if size > binary_bytes_left:
                raise GovernedValueError("governed binary byte budget exceeded")
            binary_bytes_left -= size
            return {
                object_key(NATIVE_MARKER, generated=True): walk(
                    {"profile": NATIVE_PROFILE, "kind": "bytes", "name": "Bytes"},
                    depth + 1,
                    synthetic=True,
                ),
                object_key("byte_length"): walk(size, depth + 1),
                object_key("sha256"): walk(sha256(value).hexdigest(), depth + 1),
            }
        address = id(value)
        if address in active:
            raise GovernedValueError("cyclic governed value")
        active.add(address)
        try:
            if (
                layout is not None
                and not synthetic
                and (value_type is list or value_type is dict)
            ):
                ordinal, _ = seen.setdefault(address, (len(seen), value))
                layout.append(ordinal)
            if value_type is list:
                if len(value) > MAX_NODES - nodes:
                    raise GovernedValueError("governed value exceeds node budget")
                return [walk(item, depth + 1) for item in value]
            if value_type is tuple:
                has_exact_native_fields = True
                if len(value) > MAX_NODES - nodes:
                    raise GovernedValueError("governed value exceeds node budget")
                return {
                    object_key(NATIVE_MARKER, generated=True): walk(
                        {"profile": NATIVE_PROFILE, "kind": "tuple", "name": "Tuple"},
                        depth + 1,
                        synthetic=True,
                    ),
                    object_key("items"): walk(list(value), depth + 1, synthetic=True),
                }
            if value_type is dict:
                if len(value) * 2 > MAX_NODES - nodes:
                    raise GovernedValueError("governed value exceeds node budget")
                projected_dict = {}
                for key, item in value.items():
                    key = object_key(key)
                    if layout is not None and not synthetic:
                        layout.append(key)
                    projected_dict[key] = walk(item, depth + 1)
                return projected_dict
            if value_type is RangeValue:
                marker = object_key(NATIVE_MARKER, generated=True)
                return {
                    marker: walk(
                        {"profile": NATIVE_PROFILE, "kind": "range", "name": "Range"},
                        depth + 1,
                        synthetic=True,
                    ),
                    object_key("start"): walk(value.start, depth + 1),
                    object_key("stop"): walk(value.stop, depth + 1),
                    object_key("step"): walk(value.step, depth + 1),
                }
            if value_type is ResultValue:
                if type(value.is_ok) is not bool:
                    raise GovernedValueError("invalid Result variant")
                marker = object_key(NATIVE_MARKER, generated=True)
                return {
                    marker: walk(
                        {"profile": NATIVE_PROFILE, "kind": "result", "name": "Result"},
                        depth + 1,
                        synthetic=True,
                    ),
                    object_key("variant"): walk(value.variant, depth + 1),
                    object_key("payload"): walk(value.payload, depth + 1),
                }
            if value_type is StructInstance:
                identity = object.__getattribute__(value, "native_identity")
                declaration = object.__getattribute__(value, "declaration")
                expected_kind = "struct"
            elif value_type is FountainInstance:
                identity = object.__getattribute__(value, "native_identity")
                declaration = object.__getattribute__(value, "cls_decl")
                expected_kind = "fountain"
            elif value_type is EnumValue:
                identity = object.__getattribute__(value, "native_identity")
                declaration = object.__getattribute__(value, "layout")
                expected_kind = "enum_payload"
            else:
                identity = type.__getattribute__(value_type, "__dict__").get(
                    "_thirsty_native_identity"
                )
                declaration = value_type
                expected_kind = "enum"
            if (
                type(identity) is not _NativeIdentity
                or identity.kind != expected_kind
                or not identity.registry.contains(identity, declaration)
            ):
                raise GovernedValueError("unsupported or unregistered governed value")
            metadata = {
                "profile": NATIVE_PROFILE,
                "scope_id": identity.registry.scope_id,
                "declaration_id": identity.declaration_id,
                "kind": identity.kind,
                "name": identity.name,
            }
            result = {
                object_key(NATIVE_MARKER, generated=True): walk(
                    metadata, depth + 1, synthetic=True
                )
            }
            if expected_kind == "enum":
                variant = object.__getattribute__(value, "_name_")
                members = type.__getattribute__(value_type, "_member_map_")
                if type(variant) is not str or members.get(variant) is not value:
                    raise GovernedValueError("invalid native enum variant")
                result[object_key("variant")] = walk(variant, depth + 1)
            elif expected_kind == "enum_payload":
                has_exact_native_fields = True
                variant = value.variant
                names = declaration.fields.get(variant)
                if (
                    names is None
                    or type(value.items) is not tuple
                    or len(value.items) != len(names)
                ):
                    raise GovernedValueError("invalid native enum payload")
                result[object_key("variant")] = walk(variant, depth + 1)
                result[object_key("field_names")] = walk(
                    list(names), depth + 1, synthetic=True
                )
                result[object_key("fields")] = walk(
                    dict(zip(names, value.items, strict=True)),
                    depth + 1,
                    synthetic=True,
                )
            else:
                fields = object.__getattribute__(value, "fields")
                if (
                    type(fields) is not dict
                    or len(fields) > MAX_NODES
                    or len(fields) != len(identity.fields)
                    or any(type(key) is not str for key in fields)
                    or set(fields) != set(identity.fields)
                ):
                    raise GovernedValueError("native field inventory changed")
                result[object_key("fields")] = walk(fields, depth + 1)
            return result
        except (RuntimeError, AttributeError) as exc:
            raise GovernedValueError(
                "governed value changed during projection"
            ) from exc
        finally:
            active.remove(address)

    try:
        projected = cast(dict[str, Any], walk(context, 0))
    finally:
        seen.clear()
    if has_exact_native_fields and has_dotted_key:
        try:
            canonical = prepare_context(projected).canonical
        except ContextResolutionError as exc:
            raise GovernedValueError(str(exc)) from exc
        validate_normalized_native_values(canonical)
    return projected

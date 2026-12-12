"""Run-local writable contracts for exact native lists and dictionaries.

Bindings retain object identity. A validation transaction publishes nested
constraints only after the entire input and the requested write succeed.
"""

from collections import ChainMap
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from enum import EnumType as PythonEnumType
from threading import RLock
from types import FunctionType as PythonFunction
from typing import Any, cast
from weakref import WeakSet

from utf.thirsty_lang.enum_values import EnumValue
from utf.thirsty_lang.range_value import RangeValue
from utf.thirsty_lang.result_value import ResultValue
from utf.thirsty_lang.typesys import (
    AnyType,
    BoolType,
    BytesType,
    DecimalType,
    DictType,
    EnumType,
    ErrorType,
    FloatType,
    FountainType,
    FunctionType,
    GenericType,
    InterfaceType,
    IntType,
    PositionalTupleType,
    QuenchedType,
    RangeType,
    ReservoirType,
    ResultType,
    SetType,
    StringType,
    StructType,
    TaskType,
    TupleType,
    Type,
    UnfoldType,
    VoidType,
    is_assignable,
)
from utf.thirsty_lang.unfold_value import UnfoldValue

_CONTAINER = (ReservoirType, DictType, QuenchedType)
_GRAPH_LOCK = RLock()
_ACTIVE: ContextVar["MutableContracts | None"] = ContextVar(
    "mutable_contracts", default=None
)
_MAX_DEPTH = 64
_MAX_VISITS = 100_000
_MAX_RETAINED = 65_536
MAX_DICTIONARY_ENTRIES = 1_000_000


def _refine(old: Type, new: Type) -> Type:
    """Meet gradual arguments while preserving concrete writable invariance."""
    if isinstance(old, AnyType):
        return new
    if isinstance(new, AnyType):
        return old
    if isinstance(old, ReservoirType) and isinstance(new, ReservoirType):
        return ReservoirType(_refine(old.inner_type, new.inner_type))
    if isinstance(old, QuenchedType) and isinstance(new, QuenchedType):
        return QuenchedType(_refine(old.inner_type, new.inner_type))
    if isinstance(old, SetType) and isinstance(new, SetType):
        return SetType(_refine(old.item_type, new.item_type))
    if isinstance(old, TupleType) and isinstance(new, TupleType):
        if type(old) is TupleType and type(new) is TupleType:
            return TupleType(_refine(old.item_type, new.item_type))
        if (
            isinstance(old, PositionalTupleType)
            and isinstance(new, PositionalTupleType)
            and len(old.type_args) == len(new.type_args)
        ):
            return PositionalTupleType(
                [
                    _refine(a, b)
                    for a, b in zip(old.type_args, new.type_args, strict=True)
                ]
            )
        raise TypeError(f"incompatible writable contracts {old} and {new}")
    if isinstance(old, UnfoldType) and isinstance(new, UnfoldType):
        return UnfoldType(_refine(old.item_type, new.item_type))
    if isinstance(old, ResultType) and isinstance(new, ResultType):
        return ResultType(
            _refine(old.ok_type, new.ok_type), _refine(old.err_type, new.err_type)
        )
    if isinstance(old, DictType) and isinstance(new, DictType):
        return DictType(
            _refine(old.key_type, new.key_type), _refine(old.value_type, new.value_type)
        )
    gradual = not isinstance(old, FunctionType) and not isinstance(new, FunctionType)
    if is_assignable(old, new, gradual=gradual) and is_assignable(
        new, old, gradual=gradual
    ):
        return old
    raise TypeError(f"incompatible writable contracts {old} and {new}")


def matches_runtime_type(value: Any, expected: Type) -> bool:
    """Test the native representation without binding a writable contract."""
    if isinstance(expected, AnyType):
        return True
    if isinstance(expected, FunctionType):
        if type(value) not in (PythonFunction, PythonEnumType):
            return False
        signature = vars(value).get("_thirsty_callable_signature")
        return signature is not None and is_assignable(
            signature(), expected, gradual=False
        )
    if isinstance(expected, IntType):
        return type(value) is int
    if isinstance(expected, FloatType):
        return type(value) in (int, float)
    if isinstance(expected, DecimalType):
        from utf.thirsty_lang.decimal_value import DecimalValue

        return type(value) is DecimalValue
    if isinstance(expected, RangeType):
        return type(value) is RangeValue
    if isinstance(expected, BoolType):
        return type(value) is bool
    if isinstance(expected, StringType):
        return type(value) is str
    if isinstance(expected, BytesType):
        return type(value) is bytes
    if isinstance(expected, VoidType):
        return value is None
    if isinstance(expected, ErrorType):
        return isinstance(value, Exception)
    if isinstance(expected, EnumType):
        if type(value) is EnumValue:
            return value.layout is expected.declaration_id
        return type(value) is expected.declaration_id
    if isinstance(expected, InterfaceType):
        from utf.thirsty_lang.interpreter import InterfaceInstance

        return (
            type(value) is InterfaceInstance
            and value.descriptor.declaration_id is expected.declaration_id
        )
    if isinstance(expected, FountainType):
        from utf.thirsty_lang.interpreter import FountainInstance

        return (
            type(value) is FountainInstance
            and value.cls_decl is expected.declaration_id
        )
    if isinstance(expected, StructType):
        from utf.thirsty_lang.interpreter import StructInstance

        return (
            isinstance(value, StructInstance)
            and value.declaration is expected.declaration_id
        )
    if isinstance(expected, TaskType):
        from utf.thirsty_lang import async_dns, async_https

        return (
            type(value) is async_dns.DnsTask and async_dns.supports_task_type(expected)
        ) or (
            type(value) is async_https.HttpsTask and async_https.supports_task_type(expected)
        )
    if isinstance(expected, GenericType):
        raise TypeError(f"no guest runtime representation for {expected}")
    return False


class _ContractGraph:
    def __init__(self) -> None:
        self.entries: dict[int, tuple[Any, Type]] = {}
        self.owners: WeakSet[MutableContracts] = WeakSet()


class MutableContracts:
    """One identity table per interpreter/import graph, cleared on close."""

    def __init__(self) -> None:
        self._graph = _ContractGraph()
        self._graph.owners.add(self)

    def clear(self) -> None:
        with _GRAPH_LOCK:
            graph = self._graph
            graph.owners.discard(self)
            if not graph.owners:
                graph.entries.clear()
            self._graph = _ContractGraph()
            self._graph.owners.add(self)

    def _connect(self, caller: "MutableContracts") -> None:
        """A cross-interpreter guest call joins the live object/closure graph."""
        with _GRAPH_LOCK:
            source, target = self._graph, caller._graph
            if source is target:
                return
            if len(source.entries) > len(target.entries):
                source, target = target, source
            changes: dict[int, tuple[Any, Type]] = {}
            shared: list[tuple[Any, Type]] = []
            added = 0
            for key, (value, constraint) in source.entries.items():
                existing = target.entries.get(key)
                if existing is None:
                    added += 1
                else:
                    constraint = _refine(existing[1], constraint)
                    shared.append((value, constraint))
                changes[key] = (value, constraint)
            count = len(target.entries) + added
            if count > _MAX_RETAINED:
                raise TypeError("mutable contract identity limit exceeded")
            # Independent graphs could write to the same native object under
            # different gradual contracts. Validate its present contents and
            # discover newly reachable aliases before publishing any changes.
            if shared:
                combined = ChainMap(changes, target.entries)
                changes.update(self._validate(shared, combined, count))
            target.entries.update(changes)
            for owner in tuple(source.owners):
                owner._graph = target
                target.owners.add(owner)
            source.owners.clear()
            source.entries.clear()

    @contextmanager
    def active(self) -> Iterator[None]:
        caller = _ACTIVE.get()
        if caller is not None and caller is not self:
            self._connect(caller)
        token = _ACTIVE.set(self)
        try:
            yield
        finally:
            _ACTIVE.reset(token)

    def bind(
        self,
        bindings: Iterable[tuple[Any, Type]],
        write: Callable[[], None] | None = None,
        *,
        labels: list[str] | None = None,
    ) -> None:
        with _GRAPH_LOCK:
            entries = self._graph.entries
            pending = self._validate(bindings, entries, len(entries), labels)
            if write is not None:
                write()
            entries.update(pending)

    @staticmethod
    def _validate(
        bindings: Iterable[tuple[Any, Type]],
        entries: Mapping[int, tuple[Any, Type]],
        existing_count: int,
        labels: list[str] | None = None,
    ) -> dict[int, tuple[Any, Type]]:
        pending: dict[int, tuple[Any, Type]] = {}
        visits = 0
        new_entries = 0

        def visit(value: Any, expected: Type, depth: int = 0) -> None:
            nonlocal visits, new_entries
            if depth > _MAX_DEPTH:
                raise TypeError("mutable contract nesting limit exceeded")
            visits += 1
            if visits > _MAX_VISITS:
                raise TypeError("mutable contract validation limit exceeded")
            if isinstance(expected, AnyType):
                return
            if isinstance(expected, ResultType):
                if type(value) is not ResultValue or type(value.is_ok) is not bool:
                    raise TypeError(f"typed value requires {expected}")
                payload_type = expected.ok_type if value.is_ok else expected.err_type
                visit(value.payload, payload_type, depth + 1)
                return
            if isinstance(expected, SetType):
                from utf.thirsty_lang.module_system import _OrderedSet

                if type(value) is not _OrderedSet:
                    raise TypeError(f"typed value requires {expected}")
                if not isinstance(expected.item_type, AnyType):
                    for member in value:
                        visit(member, expected.item_type, depth + 1)
                return
            if isinstance(expected, TupleType):
                if type(value) is not tuple:
                    raise TypeError(f"typed value requires {expected}")
                if isinstance(expected, PositionalTupleType):
                    if len(value) != len(expected.type_args):
                        raise TypeError(f"typed value requires {expected}")
                    for member, item_type in zip(
                        value, expected.type_args, strict=True
                    ):
                        visit(member, item_type, depth + 1)
                elif not isinstance(expected.item_type, AnyType):
                    for member in value:
                        visit(member, expected.item_type, depth + 1)
                return
            if isinstance(expected, UnfoldType):
                if type(value) is not UnfoldValue:
                    raise TypeError(f"typed value requires {expected}")
                if isinstance(expected.item_type, AnyType):
                    return
            elif not isinstance(expected, _CONTAINER):
                if not matches_runtime_type(value, expected):
                    raise TypeError(f"typed value requires {expected}")
                return
            elif type(value) is not (
                list if isinstance(expected, ReservoirType) else dict
            ):
                raise TypeError(f"typed value requires {expected}")
            key = id(value)
            seen = pending.get(key)
            existing = seen or entries.get(key)
            if existing:
                expected = _refine(existing[1], expected)
                # Nominal types compare by declaration in _refine. At this
                # point differing concrete nominal leaves have already failed.
                if seen and seen[1] == expected:
                    return
            else:
                new_entries += 1
                if existing_count + new_entries > _MAX_RETAINED:
                    raise TypeError("mutable contract identity limit exceeded")
            pending[key] = (value, expected)
            if isinstance(expected, ReservoirType):
                if not isinstance(expected.inner_type, AnyType):
                    for member in value:
                        visit(member, expected.inner_type, depth + 1)
            elif isinstance(expected, QuenchedType):
                wrapper = cast(dict[Any, Any], value)
                if (
                    len(wrapper) != 2
                    or "value" not in wrapper
                    or type(wrapper.get("type")) is not str
                ):
                    raise TypeError(
                        f"typed value requires {expected} with type and value fields"
                    )
                payload = wrapper["value"]
                if payload is not None:
                    visit(payload, expected.inner_type, depth + 1)
            elif isinstance(expected, DictType):
                for member_key, member_value in cast(dict[Any, Any], value).items():
                    visit(member_key, expected.key_type, depth + 1)
                    visit(member_value, expected.value_type, depth + 1)

        for index, (value, expected) in enumerate(bindings):
            try:
                visit(value, expected)
            except TypeError as error:
                if labels is not None:
                    raise TypeError(
                        f"field '{labels[index]}' requires {expected}: {error}"
                    ) from error
                raise
        return pending

    def check_unfold_item(self, producer: UnfoldValue, item: object) -> None:
        with _GRAPH_LOCK:
            entry = self._graph.entries.get(id(producer))
            if entry is not None and isinstance(entry[1], UnfoldType):
                self.bind(((item, entry[1].item_type),))

    def write(
        self, target: Any, key: Any, value: Any, mutation: Callable[[], None]
    ) -> None:
        with _GRAPH_LOCK:
            self._write(target, key, value, mutation)

    def _write(
        self, target: Any, key: Any, value: Any, mutation: Callable[[], None]
    ) -> None:
        entry = self._graph.entries.get(id(target))
        if entry is None:
            mutation()
            return
        contract = entry[1]
        if isinstance(contract, DictType):
            self.bind(
                ((key, contract.key_type), (value, contract.value_type)), mutation
            )
        elif isinstance(contract, ReservoirType):
            self.bind(((value, contract.inner_type),), mutation)
        elif isinstance(contract, QuenchedType):
            if type(key) is not str or key not in ("type", "value"):
                raise TypeError("Quenched requires exactly type and value fields")
            if key == "value" and value is None:
                mutation()
                return
            expected = StringType() if key == "type" else contract.inner_type
            self.bind(((value, expected),), mutation)

    def remove(self, target: Any, mutation: Callable[[], Any]) -> Any:
        with _GRAPH_LOCK:
            entry = self._graph.entries.get(id(target))
            if entry is not None and isinstance(entry[1], QuenchedType):
                raise TypeError("cannot remove required Quenched fields")
            return mutation()


def checked_removal(target: Any, mutation: Callable[[], Any]) -> Any:
    with _GRAPH_LOCK:
        registry = _ACTIVE.get()
        return mutation() if registry is None else registry.remove(target, mutation)


def checked_unfold_item(producer: UnfoldValue, item: object) -> None:
    registry = _ACTIVE.get()
    if registry is not None:
        registry.check_unfold_item(producer, item)


def checked_write(
    target: Any, key: Any, value: Any, mutation: Callable[[], None]
) -> None:
    registry = _ACTIVE.get()
    if registry is None:
        mutation()
    else:
        registry.write(target, key, value, mutation)


def checked_append(target: list[Any], value: Any, *, max_items: int) -> int:
    """Check capacity and the writable contract in the same mutation scope."""
    with _GRAPH_LOCK:
        if list.__len__(target) >= max_items:
            raise ValueError("Sequence resource limit exceeded")
        checked_write(target, None, value, lambda: target.append(value))
        return len(target)


def check_dictionary_entry(target: dict[Any, Any], key: Any) -> None:
    """Allow replacement without reserving capacity for a new entry."""
    if len(target) >= MAX_DICTIONARY_ENTRIES and key not in target:
        raise ValueError("Dictionary entry limit exceeded")


def check_dictionary_size(target: dict[Any, Any]) -> None:
    """Reject an oversized decoded or copied dictionary before exposing it."""
    if len(target) > MAX_DICTIONARY_ENTRIES:
        raise ValueError("Dictionary entry limit exceeded")


def checked_setitem(target: Any, key: Any, value: Any) -> None:
    def assign():
        if type(target) is dict:
            check_dictionary_entry(target, key)
        target[key] = value

    with _GRAPH_LOCK:
        checked_write(target, key, value, assign)

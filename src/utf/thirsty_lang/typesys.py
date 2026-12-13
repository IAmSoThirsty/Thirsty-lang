"""
Thirsty-Lang Type System
Base types, generic types, unification, and assignability checking.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from utf.thirsty_lang.effect_bounds import EffectBound, format_effects


class Type:
    """Base class for all types."""

    def __str__(self):
        return type_to_string(self)


@dataclass
class IntType(Type):
    pass


@dataclass
class FloatType(Type):
    pass


@dataclass
class DecimalType(Type):
    pass


@dataclass
class RangeType(Type):
    pass


@dataclass
class BoolType(Type):
    pass


@dataclass
class StringType(Type):
    pass


@dataclass
class BytesType(Type):
    pass


@dataclass
class VoidType(Type):
    pass


@dataclass
class AnyType(Type):
    pass


@dataclass
class ErrorType(Type):
    message: str = ""


# === Generic Types ===


@dataclass
class GenericType(Type):
    base_type: str  # "Quenched", "Reservoir", "Task", "Governed"
    type_args: list[Type] = field(default_factory=list)


class UnfoldType(GenericType):
    def __init__(self, item_type: Type | None = None):
        super().__init__(
            base_type="Unfold",
            type_args=[AnyType() if item_type is None else item_type],
        )

    @property
    def item_type(self) -> Type:
        return self.type_args[0]


class QuenchedType(GenericType):
    def __init__(self, type_arg: Type):
        super().__init__(base_type="Quenched", type_args=[type_arg])

    @property
    def inner_type(self) -> Type:
        return self.type_args[0] if self.type_args else AnyType()


class ReservoirType(GenericType):
    def __init__(self, type_arg: Type):
        super().__init__(base_type="Reservoir", type_args=[type_arg])

    @property
    def inner_type(self) -> Type:
        return self.type_args[0] if self.type_args else AnyType()


class SetType(GenericType):
    """An immutable ordered set whose iteration yields the declared item type."""

    def __init__(self, item_type: Type):
        super().__init__(base_type="Set", type_args=[item_type])

    @property
    def item_type(self) -> Type:
        return self.type_args[0]


class TupleType(GenericType):
    """An immutable, variable-length sequence with a covariant element type."""

    def __init__(self, item_type: Type):
        super().__init__(base_type="Tuple", type_args=[item_type])

    @property
    def item_type(self) -> Type:
        return self.type_args[0]


MAX_POSITIONAL_TUPLE_ITEMS = 64


class PositionalTupleType(TupleType):
    """An immutable tuple with a contract for each position."""

    def __init__(self, items: list[Type] | tuple[Type, ...]):
        if not 2 <= len(items) <= MAX_POSITIONAL_TUPLE_ITEMS:
            raise ValueError(
                f"Positional tuples require 2 to {MAX_POSITIONAL_TUPLE_ITEMS} item types"
            )
        GenericType.__init__(self, base_type="Tuple", type_args=list(items))

    @property
    def item_type(self) -> Type:
        if any(isinstance(item, AnyType) for item in self.type_args):
            return AnyType()
        choices = ValueChoiceType(tuple(self.type_args))
        if len(choices.alternatives) == 1:
            return choices.alternatives[0]
        return choices


class TaskType(GenericType):
    def __init__(self, type_arg: Type):
        super().__init__(base_type="Task", type_args=[type_arg])


class DictType(GenericType):
    def __init__(self, key_type: Type, value_type: Type):
        super().__init__(base_type="Dict", type_args=[key_type, value_type])

    @property
    def key_type(self) -> Type:
        return self.type_args[0]

    @property
    def value_type(self) -> Type:
        return self.type_args[1]


class ResultType(GenericType):
    def __init__(self, ok_type: Type, err_type: Type):
        super().__init__(base_type="Result", type_args=[ok_type, err_type])

    @property
    def ok_type(self) -> Type:
        return self.type_args[0] if len(self.type_args) > 0 else AnyType()

    @property
    def err_type(self) -> Type:
        return self.type_args[1] if len(self.type_args) > 1 else AnyType()


class GovernedType(GenericType):
    def __init__(self, type_arg: Type):
        super().__init__(base_type="Governed", type_args=[type_arg])


# === Named Types ===


@dataclass
class EnumType(Type):
    name: str
    variants: list[str] = field(default_factory=list)
    declaration_id: object | None = field(default=None, compare=False, repr=False)
    payloads: dict[str, dict[str, Type]] = field(default_factory=dict, repr=False)


@dataclass
class StructType(Type):
    name: str
    field_types: dict[str, Type] = field(default_factory=dict)
    declaration_id: object | None = field(default=None, compare=False, repr=False)


@dataclass
class InterfaceType(Type):
    name: str
    method_sigs: dict[str, "FunctionType"] = field(default_factory=dict)
    declaration_id: object | None = field(default=None, compare=False, repr=False)


@dataclass(eq=False)
class FountainType(Type):
    """An instance identified by the fountain declaration that created it."""

    name: str
    declaration_id: object = field(repr=False)

    def __eq__(self, other):
        return (
            isinstance(other, FountainType)
            and self.declaration_id is other.declaration_id
        )


@dataclass
class FountainConstructorType(AnyType):
    """A stable factory. Its initializer types belong to the defining scope."""

    instance_type: FountainType
    signature: "FunctionType | None" = field(default=None, repr=False, compare=False)


# === Type Variables ===


@dataclass
class TypeVariable(Type):
    name: str  # e.g., "T", "E"


# === Function Types ===


@dataclass
class ModuleType(Type):
    """Typed exports for a known namespace, optionally tied to one import."""

    name: str
    exports: dict[str, Type]
    import_identity: object | None = field(default=None, repr=False)


@dataclass
class FunctionType(Type):
    param_types: list[Type] = field(default_factory=list)
    return_type: Type = field(default_factory=VoidType)
    effects: EffectBound | None = None
    param_names: tuple[str, ...] | None = None
    required: int | None = None

    @property
    def minimum_arity(self) -> int:
        return len(self.param_types) if self.required is None else self.required


class TaskJoinType(FunctionType):
    """Type of the trusted Task join operation, with a result tied to its input."""

    def __init__(self):
        super().__init__([TaskType(AnyType())], AnyType())


@dataclass(eq=False)
class ConstructorType(Type):
    """A nominal constructor value, distinct from an instance of its type.

    The signature is derived on demand so forward/recursive struct placeholders
    retain their identity when their fields are populated by the checker.
    """

    instance_type: EnumType | StructType | InterfaceType

    def __post_init__(self):
        if not isinstance(self.instance_type, (EnumType, StructType, InterfaceType)):
            raise TypeError("constructor requires a nominal instance type")

    @property
    def signature(self) -> FunctionType:
        if isinstance(self.instance_type, InterfaceType):
            methods = self.instance_type.method_sigs
            return FunctionType(
                [replace(method, param_names=None) for method in methods.values()],
                self.instance_type,
                param_names=tuple(methods),
            )
        params: list[Type] = (
            list(self.instance_type.field_types.values())
            if isinstance(self.instance_type, StructType)
            else [AnyType()]
        )
        names = (
            tuple(self.instance_type.field_types)
            if isinstance(self.instance_type, StructType)
            else None
        )
        return FunctionType(params, self.instance_type, param_names=names)

    def __eq__(self, other):
        return isinstance(other, ConstructorType) and _same_type(
            self.instance_type, other.instance_type
        )


@dataclass(eq=False)
class FunctionUnionType(Type):
    """One selected callable with a known set of possible signatures.

    This is not overload dispatch: callers must satisfy every alternative.
    Keeping alternatives preserves arity, nominal identity, and known input
    restrictions that would be erased by a gradual Any common type.
    """

    alternatives: tuple[FunctionType | ConstructorType, ...]

    def __post_init__(self):
        if not self.alternatives or not all(
            isinstance(item, (FunctionType, ConstructorType))
            for item in self.alternatives
        ):
            raise ValueError("function alternatives must contain known signatures")
        unique: list[FunctionType | ConstructorType] = []
        for item in self.alternatives:
            if not any(_same_type(item, existing) for existing in unique):
                unique.append(item)
        self.alternatives = tuple(unique)

    def __eq__(self, other):
        return (
            isinstance(other, FunctionUnionType)
            and len(self.alternatives) == len(other.alternatives)
            and all(
                any(_same_type(left, right) for right in other.alternatives)
                for left in self.alternatives
            )
        )


@dataclass(eq=False)
class ValueChoiceType(Type):
    """One value selected from known alternatives, without erasing alias types.

    Whole mutable container descriptors remain alternatives: joining two lists
    does not make their existing writable element types interchangeable.
    """

    alternatives: tuple[Type, ...]

    def __post_init__(self):
        if not self.alternatives or not all(
            isinstance(item, Type) for item in self.alternatives
        ):
            raise ValueError("value alternatives must contain type descriptors")
        unique: list[Type] = []
        for value in self.alternatives:
            items = (
                value.alternatives
                if isinstance(value, (ValueChoiceType, FunctionUnionType))
                else (value,)
            )
            for item in items:
                if not any(_same_type(item, existing) for existing in unique):
                    unique.append(item)
        self.alternatives = tuple(unique)

    def __eq__(self, other):
        return (
            isinstance(other, ValueChoiceType)
            and len(self.alternatives) == len(other.alternatives)
            and all(
                any(_same_type(left, right) for right in other.alternatives)
                for left in self.alternatives
            )
        )


# === Type String Map ===

TYPE_NAME_MAP: "dict[str, type[Type]]" = {
    "Int": IntType,
    "Float": FloatType,
    "Decimal": DecimalType,
    "Range": RangeType,
    "Unfold": UnfoldType,
    "Bool": BoolType,
    "String": StringType,
    "Bytes": BytesType,
    "Void": VoidType,
    "Any": AnyType,
    "Error": ErrorType,
}


_GENERIC_ARITIES = {
    "unfold": 1,
    "quenched": 1,
    "reservoir": 1,
    "tuple": 1,
    "set": 1,
    "task": 1,
    "dict": 2,
    "result": 2,
    "governed": 1,
}


def _generic_type(base: str, arguments: list[Type]) -> GenericType:
    """Construct a known wrapper, preserving omitted-argument Any defaults."""
    base_lower = base.lower()
    if base_lower == "tuple" and len(arguments) > 1:
        return PositionalTupleType(arguments)
    arity = _GENERIC_ARITIES.get(base_lower)
    if arity is None:
        return GenericType(base_type=base, type_args=arguments)
    if len(arguments) > arity:
        raise ValueError(f"{base} accepts at most {arity} type argument(s)")
    args = arguments + [AnyType() for _ in range(arity - len(arguments))]
    if base_lower == "unfold":
        return UnfoldType(args[0])
    if base_lower == "quenched":
        return QuenchedType(args[0])
    if base_lower == "reservoir":
        return ReservoirType(args[0])
    if base_lower == "tuple":
        return TupleType(args[0])
    if base_lower == "set":
        return SetType(args[0])
    if base_lower == "task":
        return TaskType(args[0])
    if base_lower == "dict":
        return DictType(args[0], args[1])
    if base_lower == "result":
        return ResultType(args[0], args[1])
    return GovernedType(args[0])


def is_portable_key_type(descriptor: Type, *, template: bool = False) -> bool:
    """Use resolved types while enums are still distinct from mutable nominals."""
    if isinstance(descriptor, ValueChoiceType):
        return all(
            is_portable_key_type(item, template=template)
            for item in descriptor.alternatives
        )
    if isinstance(descriptor, (SetType, TupleType)):
        return all(
            is_portable_key_type(item, template=template)
            for item in descriptor.type_args
        )
    if template and isinstance(descriptor, TypeVariable):
        return True
    return type(descriptor) in (
        AnyType,
        BoolType,
        BytesType,
        EnumType,
        FloatType,
        IntType,
        StringType,
        VoidType,
    )


def _annotated_generic(base: str, arguments: list[Type]) -> GenericType:
    # Check both the alias template and each instantiation. Internal joins
    # may contain alternatives that cannot appear in a source annotation.
    result = _generic_type(base, arguments)
    if isinstance(result, SetType) and not is_portable_key_type(
        result.item_type, template=True
    ):
        raise ValueError("Set members must be immutable collection keys")
    return result


def _type_arguments(name: str, opening: int) -> list[str]:
    """Read one balanced argument list; no ignored suffixes or empty slots."""
    arguments = []
    depth = 1
    start = opening + 1
    for offset in range(start, len(name)):
        char = name[offset]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                if offset != len(name) - 1:
                    raise ValueError("unexpected text after generic type arguments")
                argument = name[start:offset].strip()
                if argument:
                    arguments.append(argument)
                elif arguments:
                    raise ValueError("empty generic type argument")
                return arguments
        elif char == "," and depth == 1:
            argument = name[start:offset].strip()
            if not argument:
                raise ValueError("empty generic type argument")
            arguments.append(argument)
            start = offset + 1
    raise ValueError("unclosed generic type arguments")


class UnknownTypeName(ValueError):
    def __init__(self, name: str, *, generic: bool = False) -> None:
        kind = "generic type" if generic else "type name"
        super().__init__(f"unknown {kind} '{name}'")


def _check_alias_expansion(descriptor: Type) -> None:
    pending = [(descriptor, 1)]
    visited = 0
    while pending:
        current, depth = pending.pop()
        visited += 1
        if depth > 64 or visited > 1024:
            raise ValueError("type alias expansion exceeds the size or nesting limit")
        if isinstance(current, GenericType):
            pending.extend((child, depth + 1) for child in current.type_args)
        elif isinstance(current, FunctionType):
            pending.append((current.return_type, depth + 1))
            pending.extend((child, depth + 1) for child in current.param_types)


@dataclass(frozen=True)
class TypeAlias:
    name: str
    parameters: tuple[str, ...]
    target: Type

    def instantiate(self, arguments: list[Type]) -> Type:
        if len(arguments) != len(self.parameters):
            raise ValueError(
                f"type alias '{self.name}' requires {len(self.parameters)} type argument(s), "
                f"got {len(arguments)}"
            )
        if not self.parameters:
            return self.target
        substitutions = dict(zip(self.parameters, arguments, strict=True))

        def substitute(current: Type) -> Type:
            if isinstance(current, TypeVariable):
                return substitutions[current.name]
            if isinstance(current, GenericType):
                return _annotated_generic(
                    current.base_type, [substitute(arg) for arg in current.type_args]
                )
            if isinstance(current, FunctionType):
                return FunctionType(
                    [substitute(param) for param in current.param_types],
                    substitute(current.return_type),
                )
            return current

        expanded = substitute(self.target)
        _check_alias_expansion(expanded)
        return expanded


def compile_type_alias(
    name: str,
    parameters: tuple[str, ...],
    target: str,
    *,
    nominals: dict[str, Type],
    aliases: dict[str, TypeAlias],
) -> TypeAlias:
    """Capture a template using the earlier declarations in its own module."""
    reserved = (
        set(_GENERIC_ARITIES) | {"callable"} | {key.lower() for key in TYPE_NAME_MAP}
    )
    if name.lower() in reserved or name in aliases or name in nominals:
        raise ValueError(f"duplicate or reserved type name '{name}'")
    if len(dict.fromkeys(parameters)) != len(parameters):
        raise ValueError(f"duplicate parameter in type alias '{name}'")
    if any(parameter.lower() in reserved for parameter in parameters):
        raise ValueError(f"reserved type parameter in alias '{name}'")
    if len(target) > 4096 or target.count("[") > 64 or len(parameters) > 64:
        raise ValueError(f"type alias '{name}' exceeds the size or nesting limit")

    def resolve(leaf: str) -> Type | None:
        if leaf in parameters:
            return TypeVariable(leaf)
        if leaf in nominals:
            return nominals[leaf]
        canonical = leaf.capitalize()
        if leaf.islower() and canonical in TYPE_NAME_MAP:
            return TYPE_NAME_MAP[canonical]()
        return None

    descriptor = type_from_name(
        target,
        resolve,
        require_known=True,
        resolve_alias=lambda base: (
            aliases.get(base) if base not in parameters else None
        ),
    )
    _check_alias_expansion(descriptor)
    return TypeAlias(name, parameters, descriptor)


def type_from_name(
    name: str,
    resolver: Callable[[str], Type | None] | None = None,
    *,
    require_known: bool = False,
    resolve_alias: Callable[[str], TypeAlias | None] | None = None,
) -> Type:
    """Resolve a type expression, including nominal names inside generics.

    The optional resolver receives each trimmed leaf name before built-in
    lookup. Return a Type to preserve that exact object, or None to use the
    existing built-in/unknown-name fallback. This lets callers retain lexical
    nominal bindings and supply primitive aliases without a global registry.
    Resolver exceptions propagate. Unknown leaf names remain Any; unknown
    generic constructors remain GenericType unless require_known is set.
    In checked source, known bare wrappers use the same Any defaults as
    an omitted argument in a parameterized wrapper. Malformed
    bracket/comma syntax and excess known-wrapper arguments raise ValueError.
    """
    used_alias = False

    def parse(expression: str) -> Type:
        nonlocal used_alias
        expression = expression.strip()
        opening = expression.find("[")
        base = expression[:opening].strip() if opening >= 0 else expression
        if "]" in base or "," in base or (opening >= 0 and not base):
            raise ValueError("invalid bracket or comma in type name")
        alias = resolve_alias(base) if resolve_alias is not None else None
        if alias is not None:
            used_alias = True
            arguments = _type_arguments(expression, opening) if opening >= 0 else []
            return alias.instantiate([parse(arg) for arg in arguments])
        if opening >= 0:
            arguments = _type_arguments(expression, opening)
            if base.casefold() == "callable":
                if not arguments:
                    raise ValueError("Callable requires a result type")
                *parameters, result = [parse(arg) for arg in arguments]
                return FunctionType(parameters, result)
            if require_known and base.lower() not in _GENERIC_ARITIES:
                raise UnknownTypeName(base, generic=True)
            return _annotated_generic(base, [parse(arg) for arg in arguments])
        if resolver is not None:
            resolved = resolver(base)
            if resolved is not None:
                if not isinstance(resolved, Type):
                    raise TypeError("type name resolver must return a Type or None")
                return resolved
        cls = TYPE_NAME_MAP.get("Decimal" if base.casefold() == "decimal" else base)
        if cls is not None:
            return cls()
        if require_known:
            if base.lower() in _GENERIC_ARITIES:
                return _generic_type(base, [])
            raise UnknownTypeName(base)
        return AnyType()

    result = parse(name)
    if used_alias:
        _check_alias_expansion(result)
    return result


# === Type Unification & Assignability ===

WIDENING_RULES: dict[type, list[type]] = {
    IntType: [FloatType],
    FloatType: [],
    BoolType: [],
    StringType: [],
}


def _same_nominal_declaration(
    left: EnumType | StructType | InterfaceType | FountainType,
    right: EnumType | StructType | InterfaceType | FountainType,
) -> bool:
    """Use supplied declaration identity without traversing recursive fields.

    Two legacy manually constructed descriptors retain their structural/name
    comparison. An identified declaration does not match an unidentified one.
    Dataclass equality remains available for structural descriptor comparison;
    assignability and unification use this nominal declaration contract.
    """
    if left.declaration_id is not None or right.declaration_id is not None:
        return left.declaration_id is right.declaration_id
    return left == right


TYPE_TEST_TARGETS = (
    AnyType,
    BoolType,
    BytesType,
    DecimalType,
    FloatType,
    IntType,
    RangeType,
    StringType,
    VoidType,
    EnumType,
    StructType,
    InterfaceType,
    FountainType,
)


def narrow_type_test(known: Type, target: Type, truth: bool) -> Type:
    """Intersect a read type with a proven runtime test or subtract exact matches."""
    if isinstance(target, AnyType):
        return known
    choices = known.alternatives if isinstance(known, ValueChoiceType) else (known,)
    selected: list[Type] = []
    for choice in choices:
        if _same_type(choice, target) or (
            isinstance(choice, IntType) and isinstance(target, FloatType)
        ):
            if truth:
                selected.append(choice)
        elif not truth:
            selected.append(choice)
        elif (
            isinstance(choice, AnyType)
            or (isinstance(choice, FloatType) and isinstance(target, IntType))
            or not isinstance(choice, TYPE_TEST_TARGETS)
        ):
            selected.append(target)
    if not selected:
        return known  # The checker does not infer a type from an unreachable path.
    result = ValueChoiceType(tuple(selected))
    return result.alternatives[0] if len(result.alternatives) == 1 else result


def _same_type(left: Type, right: Type) -> bool:
    """Exact descriptor equivalence, never gradual mutual assignability."""
    if left is right:
        return True
    if type(left) is not type(right):
        return False
    if (
        isinstance(left, ModuleType)
        and isinstance(right, ModuleType)
        and (left.import_identity is not None or right.import_identity is not None)
    ):
        return left.import_identity is right.import_identity
    if isinstance(
        left, (EnumType, StructType, InterfaceType, FountainType)
    ) and isinstance(right, (EnumType, StructType, InterfaceType, FountainType)):
        return _same_nominal_declaration(left, right)
    if isinstance(left, GenericType) and isinstance(right, GenericType):
        return (
            left.base_type == right.base_type
            and len(left.type_args) == len(right.type_args)
            and all(
                _same_type(a, b)
                for a, b in zip(left.type_args, right.type_args, strict=True)
            )
        )
    if isinstance(left, FunctionType) and isinstance(right, FunctionType):
        return (
            left.effects == right.effects
            and left.param_names == right.param_names
            and left.minimum_arity == right.minimum_arity
            and len(left.param_types) == len(right.param_types)
            and all(
                _same_type(a, b)
                for a, b in zip(left.param_types, right.param_types, strict=True)
            )
            and _same_type(left.return_type, right.return_type)
        )
    return left == right


def unify(t1: Type, t2: Type) -> Type:
    """Find the most specific common supertype of t1 and t2."""
    if isinstance(t1, AnyType) or isinstance(t2, AnyType):
        return AnyType()
    if isinstance(
        t1, (FunctionType, ConstructorType, FunctionUnionType)
    ) and isinstance(t2, (FunctionType, ConstructorType, FunctionUnionType)):
        left = t1.alternatives if isinstance(t1, FunctionUnionType) else (t1,)
        right = t2.alternatives if isinstance(t2, FunctionUnionType) else (t2,)
        joined = FunctionUnionType((*left, *right))
        return joined.alternatives[0] if len(joined.alternatives) == 1 else joined
    if isinstance(t1, ValueChoiceType) or isinstance(t2, ValueChoiceType):
        joined_values = ValueChoiceType((t1, t2))
        return (
            joined_values.alternatives[0]
            if len(joined_values.alternatives) == 1
            else joined_values
        )
    if type(t1) is type(t2):
        if (
            isinstance(t1, ModuleType)
            and isinstance(t2, ModuleType)
            and (t1.import_identity is not None or t2.import_identity is not None)
        ):
            return t1 if _same_type(t1, t2) else ValueChoiceType((t1, t2))
        if isinstance(
            t1, (EnumType, StructType, InterfaceType, FountainType)
        ) and isinstance(t2, (EnumType, StructType, InterfaceType, FountainType)):
            return (
                t1 if _same_nominal_declaration(t1, t2) else ValueChoiceType((t1, t2))
            )
        if isinstance(t1, GenericType) and isinstance(t2, GenericType):
            if t1.base_type != t2.base_type or len(t1.type_args) != len(t2.type_args):
                return ValueChoiceType((t1, t2))
            if t1.base_type in ("Reservoir", "Dict", "Quenched", "Unfold"):
                return t1 if _same_type(t1, t2) else ValueChoiceType((t1, t2))
            args = [
                unify(left, right)
                for left, right in zip(t1.type_args, t2.type_args, strict=True)
            ]
            if type(t1) is GenericType:
                return GenericType(t1.base_type, args)
            return _generic_type(t1.base_type, args)
        if isinstance(t1, TypeVariable) and isinstance(t2, TypeVariable):
            return t1 if t1.name == t2.name else ValueChoiceType((t1, t2))
        return t1
    # Widening
    if isinstance(t1, IntType) and isinstance(t2, FloatType):
        return FloatType()
    if isinstance(t1, FloatType) and isinstance(t2, IntType):
        return FloatType()
    # Heterogeneous known values retain their alternatives. Only a gradual Any
    # input above can erase known constraints at this boundary.
    return ValueChoiceType((t1, t2))


def is_assignable(source: Type, target: Type, *, gradual: bool = True) -> bool:
    """Check assignment compatibility, optionally requiring evidence from Any."""
    if isinstance(target, AnyType):
        return True
    if isinstance(source, AnyType) and not isinstance(source, FountainConstructorType):
        return gradual
    if isinstance(source, (FunctionUnionType, ValueChoiceType)):
        return all(
            is_assignable(item, target, gradual=gradual) for item in source.alternatives
        )
    if isinstance(target, (FunctionUnionType, ValueChoiceType)):
        return any(
            is_assignable(source, item, gradual=gradual) for item in target.alternatives
        )
    if isinstance(source, FountainConstructorType):
        if not isinstance(target, FunctionType):
            return False
        if source.signature is None:
            return gradual
        # A direct call constructs an instance. Both hosts expose an Any result
        # when the same factory is passed through a callable contract.
        callback = replace(source.signature, return_type=AnyType())
        return is_assignable(callback, target, gradual=False)
    if isinstance(source, ConstructorType):
        if isinstance(target, ConstructorType):
            return _same_type(source.instance_type, target.instance_type)
        if isinstance(target, FunctionType):
            return is_assignable(source.signature, target, gradual=gradual)
        return False
    if isinstance(source, PositionalTupleType) and type(target) is TupleType:
        return all(
            is_assignable(item, target.item_type, gradual=gradual)
            for item in source.type_args
        )
    if isinstance(target, ConstructorType):
        # A function may match a constructor's call signature without exposing
        # its nominal identity or (for enums) its variant members.
        return False
    if isinstance(source, TaskJoinType) and type(target) is FunctionType:
        if len(target.param_types) != 1:
            return False
        argument = target.param_types[0]
        if not isinstance(argument, TaskType):
            return False
        result = argument.type_args[0]
        if type(result) is TupleType and isinstance(result.item_type, AnyType):
            # DNS is the only task adapter with a homogeneous tuple result.
            result = TupleType(StringType())
        specialized = FunctionType(source.param_types, result)
        return is_assignable(specialized, target, gradual=False)
    if type(source) is type(target):
        if (
            isinstance(source, ModuleType)
            and isinstance(target, ModuleType)
            and (
                source.import_identity is not None or target.import_identity is not None
            )
        ):
            return _same_type(source, target)
        if isinstance(
            source, (EnumType, StructType, InterfaceType, FountainType)
        ) and isinstance(target, (EnumType, StructType, InterfaceType, FountainType)):
            return _same_nominal_declaration(source, target)
        if isinstance(source, GenericType) and isinstance(target, GenericType):
            if _same_type(source, target):
                return True
            if not gradual and source.base_type in (
                "Reservoir",
                "Dict",
                "Quenched",
                "Unfold",
            ):
                return False
            return (
                source.base_type == target.base_type
                and len(source.type_args) == len(target.type_args)
                and all(
                    is_assignable(left, right, gradual=gradual)
                    and (
                        source.base_type
                        not in ("Reservoir", "Dict", "Quenched", "Unfold")
                        or is_assignable(right, left, gradual=gradual)
                    )
                    for left, right in zip(
                        source.type_args, target.type_args, strict=True
                    )
                )
            )
        if isinstance(source, FunctionType) and isinstance(target, FunctionType):
            if source.minimum_arity > target.minimum_arity:
                return False
            if (
                target.param_names is not None
                and source.param_names != target.param_names
            ):
                return False
            if target.effects is not None and (
                source.effects is None or not source.effects <= target.effects
            ):
                return False
            if len(source.param_types) != len(target.param_types):
                return False
            for sp, tp in zip(source.param_types, target.param_types, strict=True):
                if not is_assignable(tp, sp, gradual=gradual):
                    return False
            return is_assignable(
                source.return_type, target.return_type, gradual=gradual
            )
        if isinstance(source, TypeVariable) and isinstance(target, TypeVariable):
            return source.name == target.name
        return True  # same type
    # Int -> Float widening
    if isinstance(source, IntType) and isinstance(target, FloatType):
        return True
    # Different type constructors are not assignable. (Same-named enums/structs
    # are already accepted above by the same-class check.)
    return False


def type_to_string(t: Type) -> str:
    """Convert a Type object to its string representation."""
    if isinstance(t, IntType):
        return "Int"
    elif isinstance(t, FloatType):
        return "Float"
    elif isinstance(t, DecimalType):
        return "Decimal"
    elif isinstance(t, RangeType):
        return "Range"
    elif isinstance(t, UnfoldType):
        if isinstance(t.item_type, AnyType):
            return "Unfold"
        return f"Unfold[{type_to_string(t.item_type)}]"
    elif isinstance(t, BoolType):
        return "Bool"
    elif isinstance(t, StringType):
        return "String"
    elif isinstance(t, BytesType):
        return "Bytes"
    elif isinstance(t, VoidType):
        return "Void"
    elif isinstance(t, FountainConstructorType):
        return f"Constructor[{type_to_string(t.instance_type)}]"
    elif isinstance(t, AnyType):
        return "Any"
    elif isinstance(t, ErrorType):
        return "Error"
    elif isinstance(t, ModuleType):
        return t.name
    elif isinstance(t, QuenchedType):
        return f"Quenched[{type_to_string(t.inner_type)}]"
    elif isinstance(t, ReservoirType):
        return f"Reservoir[{type_to_string(t.inner_type)}]"
    elif isinstance(t, TaskType):
        inner = type_to_string(t.type_args[0]) if t.type_args else "Any"
        return f"Task[{inner}]"
    elif isinstance(t, ResultType):
        ok = type_to_string(t.ok_type)
        err = type_to_string(t.err_type)
        return f"Result[{ok}, {err}]"
    elif isinstance(t, GovernedType):
        inner = type_to_string(t.type_args[0]) if t.type_args else "Any"
        return f"Governed[{inner}]"
    elif isinstance(t, EnumType):
        return t.name
    elif isinstance(t, StructType):
        return t.name
    elif isinstance(t, (InterfaceType, FountainType)):
        return t.name
    elif isinstance(t, TypeVariable):
        return t.name
    elif isinstance(t, FunctionType):
        params = ", ".join(type_to_string(p) for p in t.param_types)
        ret = type_to_string(t.return_type)
        rendered = format_effects(sorted(t.effects)) if t.effects is not None else ""
        return f"({params}) -> {ret}{rendered}"
    elif isinstance(t, ConstructorType):
        return f"Constructor[{type_to_string(t.instance_type)}]"
    elif isinstance(t, FunctionUnionType):
        variants = sorted(type_to_string(item) for item in t.alternatives)
        return "CallableChoice[" + " | ".join(variants) + "]"
    elif isinstance(t, ValueChoiceType):
        variants = sorted(type_to_string(item) for item in t.alternatives)
        return "ValueChoice[" + " | ".join(variants) + "]"
    elif isinstance(t, GenericType):
        args = ", ".join(type_to_string(a) for a in t.type_args)
        return f"{t.base_type}[{args}]"
    else:
        return str(t)

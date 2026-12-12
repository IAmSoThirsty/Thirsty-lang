"""Checked variable declarations and mutation operands."""

from dataclasses import dataclass

from utf.thirsty_lang.ast import Expr, Identifier
from utf.thirsty_lang.typesys import StringType, Type


@dataclass(frozen=True)
class DeclareVariable:
    name: str
    annotation: str | None
    binding_type: Type
    initializer: Expr | None
    initializer_type: Type | None
    mutable: bool


@dataclass(frozen=True)
class DeclareSymbol:
    name: str
    binding_type: StringType


@dataclass(frozen=True)
class MemberDestination:
    receiver: Expr
    receiver_type: Type
    name: str


@dataclass(frozen=True)
class IndexDestination:
    receiver: Expr
    receiver_type: Type
    key: Expr
    key_type: Type


WriteDestination = Identifier | MemberDestination | IndexDestination


@dataclass(frozen=True)
class AssignValue:
    destination: WriteDestination
    value: Expr
    value_type: Type
    target_types: tuple[Type, ...]


WriteInstruction = DeclareVariable | DeclareSymbol | AssignValue

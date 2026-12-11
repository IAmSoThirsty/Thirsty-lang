"""Checked operands and types for governed Node expression lowering."""

from dataclasses import dataclass

from utf.thirsty_lang.ast import Expr
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.typesys import DictType, ReservoirType, Type


@dataclass(frozen=True, slots=True)
class BinaryInstruction:
    operator: TokenType
    left: Expr
    right: Expr
    left_type: Type
    right_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class UnaryInstruction:
    operator: TokenType
    operand: Expr
    operand_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class CombineInstruction:
    operator: str
    left: Expr
    right: Expr
    left_type: Type
    right_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class GuardExpressionInstruction:
    condition: Expr
    condition_type: Type
    value: Expr
    value_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class TypeTestInstruction:
    value: Expr
    value_type: Type
    annotation: str
    target_type: Type


@dataclass(frozen=True, slots=True)
class MemberInstruction:
    receiver: Expr
    member: str
    receiver_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class IndexInstruction:
    receiver: Expr
    index: Expr
    receiver_type: Type
    index_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class SliceInstruction:
    receiver: Expr
    bounds: tuple[Expr | None, Expr | None, Expr | None]
    receiver_type: Type
    bound_types: tuple[Type | None, ...]
    result_type: Type


@dataclass(frozen=True, slots=True)
class ComprehensionClauseInstruction:
    variable: str
    iterable: Expr
    iterable_type: Type
    element_type: Type
    condition: Expr | None
    condition_type: Type | None


@dataclass(frozen=True, slots=True)
class ReservoirComprehensionInstruction:
    clauses: tuple[ComprehensionClauseInstruction, ...]
    projection: Expr
    result_type: ReservoirType


@dataclass(frozen=True, slots=True)
class DictComprehensionInstruction:
    clauses: tuple[ComprehensionClauseInstruction, ...]
    key: Expr
    value: Expr
    result_type: DictType


ExpressionInstruction = (
    BinaryInstruction
    | UnaryInstruction
    | CombineInstruction
    | GuardExpressionInstruction
    | TypeTestInstruction
    | MemberInstruction
    | IndexInstruction
    | SliceInstruction
    | ReservoirComprehensionInstruction
    | DictComprehensionInstruction
)

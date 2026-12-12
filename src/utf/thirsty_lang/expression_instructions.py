"""Checked operands and types for governed Node expression lowering."""

from dataclasses import dataclass

from utf.thirsty_lang.ast import Expr
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.typesys import (
    DictType,
    QuenchedType,
    ReservoirType,
    ResultType,
    SetType,
    Type,
)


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
class SetComprehensionInstruction:
    clauses: tuple[ComprehensionClauseInstruction, ...]
    projection: Expr
    result_type: SetType


@dataclass(frozen=True, slots=True)
class DictComprehensionInstruction:
    clauses: tuple[ComprehensionClauseInstruction, ...]
    key: Expr
    value: Expr
    result_type: DictType


@dataclass(frozen=True, slots=True)
class ReservoirLiteralInstruction:
    elements: tuple[Expr, ...]
    element_types: tuple[Type, ...]
    result_type: ReservoirType


@dataclass(frozen=True, slots=True)
class DictLiteralEntry:
    key: Expr
    value: Expr
    key_type: Type
    value_type: Type


@dataclass(frozen=True, slots=True)
class DictLiteralInstruction:
    entries: tuple[DictLiteralEntry, ...]
    result_type: DictType


@dataclass(frozen=True, slots=True)
class ResultLiteralInstruction:
    is_ok: bool
    value: Expr
    result_type: ResultType


@dataclass(frozen=True, slots=True)
class QuenchedLiteralInstruction:
    type_tag: str
    value: Expr | None
    value_type: Type | None
    result_type: QuenchedType


@dataclass(frozen=True, slots=True)
class FloodInstruction:
    target: Expr
    target_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class DripInstruction:
    target: Expr
    target_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class EvaporateInstruction:
    target: Expr
    target_type: Type
    result_type: Type


@dataclass(frozen=True, slots=True)
class CondenseInstruction:
    target: Expr
    target_type: Type
    result_type: Type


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
    | SetComprehensionInstruction
    | DictComprehensionInstruction
    | ReservoirLiteralInstruction
    | DictLiteralInstruction
    | ResultLiteralInstruction
    | QuenchedLiteralInstruction
    | FloodInstruction
    | DripInstruction
    | EvaporateInstruction
    | CondenseInstruction
)

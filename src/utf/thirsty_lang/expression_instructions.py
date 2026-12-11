"""Checked operands and types for governed Node expression lowering."""

from dataclasses import dataclass

from utf.thirsty_lang.ast import Expr
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.typesys import Type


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


ExpressionInstruction = (
    BinaryInstruction
    | UnaryInstruction
    | CombineInstruction
    | GuardExpressionInstruction
    | TypeTestInstruction
)

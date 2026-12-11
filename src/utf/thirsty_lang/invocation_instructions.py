"""Typed operands for direct and conditional calls in governed Node builds."""

from dataclasses import dataclass

from utf.thirsty_lang.ast import Expr
from utf.thirsty_lang.typesys import Type


@dataclass(frozen=True, slots=True)
class CallInstruction:
    callee: Expr | str
    callee_type: Type
    arguments: tuple[Expr, ...]
    argument_types: tuple[Type, ...]
    argument_names: tuple[str, ...]
    result_type: Type


@dataclass(frozen=True, slots=True)
class PipelineInstruction:
    value: Expr
    value_type: Type
    stage: Expr
    stage_type: Type
    return_input: bool
    result_type: Type


InvocationInstruction = CallInstruction | PipelineInstruction

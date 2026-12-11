"""Checked operands and bodies for structured control flow."""

from dataclasses import dataclass
from typing import Literal

from utf.thirsty_lang.ast import BlockStmt, Expr, Stmt
from utf.thirsty_lang.typesys import Type


@dataclass(frozen=True)
class BranchInstruction:
    condition: Expr
    condition_type: Type
    then_body: Stmt
    else_body: Stmt | None


@dataclass(frozen=True)
class MatchCase:
    label: str
    body: BlockStmt
    bindings: tuple[tuple[str, Type], ...] | None


@dataclass(frozen=True)
class MatchInstruction:
    subject: Expr
    subject_type: Type
    constructor: Expr
    constructor_type: Type
    cases: tuple[MatchCase, ...]


@dataclass(frozen=True)
class WhileInstruction:
    condition: Expr
    condition_type: Type
    body: Stmt


@dataclass(frozen=True)
class CStyleForInstruction:
    initializer: Stmt
    condition: Expr
    condition_type: Type
    update: Stmt
    body: BlockStmt


@dataclass(frozen=True)
class ForEachInstruction:
    binding: str
    iterable: Expr
    iterable_type: Type
    element_type: Type
    body: Stmt


@dataclass(frozen=True)
class TimesInstruction:
    count: Expr
    count_type: Type
    body: Stmt


@dataclass(frozen=True)
class LoopTransferInstruction:
    operation: Literal["break", "continue"]


@dataclass(frozen=True)
class ReturnInstruction:
    value: Expr | None
    value_type: Type
    return_type: Type | None


@dataclass(frozen=True)
class YieldInstruction:
    value: Expr
    value_type: Type
    item_type: Type


@dataclass(frozen=True)
class ThrowInstruction:
    value: Expr
    value_type: Type


@dataclass(frozen=True)
class RecoveryHandler:
    binding: str | None
    binding_type: Type | None
    body: Stmt


@dataclass(frozen=True)
class SpillageInstruction:
    body: Stmt
    handler: RecoveryHandler | None


@dataclass(frozen=True)
class CleanupInstruction:
    body: Stmt
    finalizer: Stmt


ControlFlowInstruction = (
    BranchInstruction
    | MatchInstruction
    | WhileInstruction
    | CStyleForInstruction
    | ForEachInstruction
    | TimesInstruction
    | LoopTransferInstruction
    | ReturnInstruction
    | YieldInstruction
    | ThrowInstruction
    | SpillageInstruction
    | CleanupInstruction
)

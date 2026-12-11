"""Facts guaranteed by the value of a source guard."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from utf.thirsty_lang.ast import (
    BinaryOp,
    BoolLiteral,
    Expr,
    Identifier,
    MemberAccess,
    NoneLiteral,
    TypeTest,
    UnaryOp,
)
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.typesys import Type


@dataclass(frozen=True)
class TypeGuard:
    identity: tuple[type[Type], int]
    target: Type = field(compare=False)


GuardKind = Literal["present", "result_ok"] | TypeGuard
GuardFacts = dict[tuple[str, GuardKind], bool]


def merge_facts(facts: GuardFacts, additional: GuardFacts) -> None:
    """Accumulate facts along a path without deriving anything from conflicts."""
    for key, value in additional.items():
        if key not in facts or facts[key] == value:
            facts[key] = value
        else:
            del facts[key]


def _both(first: GuardFacts, second: GuardFacts) -> GuardFacts:
    """Combine facts on one path without using contradictions to prove a type."""
    result = first.copy()
    merge_facts(result, second)
    return result


def _either(first: GuardFacts, second: GuardFacts) -> GuardFacts:
    return {key: value for key, value in first.items() if second.get(key) == value}


def branch_continuation(
    yes: GuardFacts,
    no: GuardFacts,
    after_then: GuardFacts | None,
    after_else: GuardFacts | None,
) -> GuardFacts | None:
    """Keep facts shared by all paths that can reach the following statement."""
    paths = [
        _both(condition, continuation)
        for condition, continuation in ((yes, after_then), (no, after_else))
        if continuation is not None
    ]
    if len(paths) == 2:
        return _either(paths[0], paths[1])
    return paths[0] if paths else None


def _result_flag(expr: Expr) -> tuple[str, bool] | None:
    if (
        isinstance(expr, MemberAccess)
        and isinstance(expr.obj, Identifier)
        and expr.member in ("is_ok", "is_err")
    ):
        return expr.obj.name, expr.member == "is_ok"
    return None


def _one(name: str, kind: GuardKind, truth: bool) -> tuple[GuardFacts, GuardFacts]:
    return {(name, kind): truth}, {(name, kind): not truth}


def guard_facts(
    expr: Expr, depth: int = 0, *, type_guards: Mapping[int, TypeGuard] | None = None
) -> tuple[GuardFacts, GuardFacts]:
    """Return candidate facts for truthy and falsey outcomes."""
    if depth >= 64:
        return {}, {}
    if (
        isinstance(expr, TypeTest)
        and isinstance(expr.value, Identifier)
        and type_guards is not None
        and (guard := type_guards.get(id(expr))) is not None
    ):
        return _one(expr.value.name, guard, True)
    flag = _result_flag(expr)
    if flag is not None:
        return _one(flag[0], "result_ok", flag[1])
    if isinstance(expr, UnaryOp) and expr.op == TokenType.NOT:
        yes, no = guard_facts(expr.operand, depth + 1, type_guards=type_guards)
        return no, yes
    if isinstance(expr, BinaryOp):
        if expr.op in (TokenType.AND, TokenType.OR):
            left_yes, left_no = guard_facts(
                expr.left, depth + 1, type_guards=type_guards
            )
            right_yes, right_no = guard_facts(
                expr.right, depth + 1, type_guards=type_guards
            )
            if expr.op == TokenType.AND:
                return (
                    _both(left_yes, right_yes),
                    _either(left_no, _both(left_yes, right_no)),
                )
            return (
                _either(left_yes, _both(left_no, right_yes)),
                _both(left_no, right_no),
            )
        if expr.op in (TokenType.EQEQ, TokenType.NE):
            equal = expr.op == TokenType.EQEQ
            for tested, literal in ((expr.left, expr.right), (expr.right, expr.left)):
                if isinstance(tested, Identifier) and isinstance(literal, NoneLiteral):
                    return _one(tested.name, "present", not equal)
                flag = _result_flag(tested)
                if flag is not None and isinstance(literal, BoolLiteral):
                    flag_truth = literal.value if equal else not literal.value
                    return _one(flag[0], "result_ok", flag[1] == flag_truth)
    return {}, {}

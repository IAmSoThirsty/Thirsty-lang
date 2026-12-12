"""Successful completion types of a checked anonymous function body."""

from dataclasses import dataclass

from utf.thirsty_lang.ast import (
    AssignStmt,
    BlockStmt,
    BoolLiteral,
    CascadeCall,
    CleanupStmt,
    CStyleForStmt,
    ExprStmt,
    ForStmt,
    IfStmt,
    IntLiteral,
    LoopControlStmt,
    MatchStmt,
    PourStmt,
    ReturnStmt,
    SpillageStmt,
    Stmt,
    SymbolStmt,
    ThrowStmt,
    TimesStmt,
    VariableDecl,
    WhileStmt,
)
from utf.thirsty_lang.typesys import AnyType, Type, VoidType, unify


def _merge(left: Type | None, right: Type | None) -> Type | None:
    # None represents the absence of this kind of completion. VoidType is an
    # actual completion with the guest none value.
    if left is None:
        return right
    if right is None:
        return left
    return unify(left, right)


@dataclass(frozen=True)
class _Completion:
    normal: Type | None = None
    returned: Type | None = None
    breaks: bool = False
    continues: bool = False

    def either(self, other: "_Completion") -> "_Completion":
        return _Completion(
            _merge(self.normal, other.normal),
            _merge(self.returned, other.returned),
            self.breaks or other.breaks,
            self.continues or other.continues,
        )

    def followed_by(self, next_step: "_Completion") -> "_Completion":
        return _Completion(
            next_step.normal,
            _merge(self.returned, next_step.returned),
            self.breaks or next_step.breaks,
            self.continues or next_step.continues,
        )


def infer_lambda_result(body: Stmt, values: dict[int, Type]) -> Type:
    """Join reachable explicit results and the body's implicit value."""

    def loop(
        body: Stmt,
        *,
        can_skip: bool,
        can_finish: bool,
        update: Stmt | None = None,
    ) -> _Completion:
        iteration = visit(body)
        returned = iteration.returned
        normal: Type | None = VoidType() if can_skip or iteration.breaks else None
        if iteration.normal is not None or iteration.continues:
            if update is not None:
                updated = visit(update)
                returned = _merge(returned, updated.returned)
                completed = updated.normal
            else:
                completed = iteration.normal
                if iteration.continues:
                    completed = _merge(completed, VoidType())
            if can_finish:
                normal = _merge(normal, completed)
        return _Completion(normal, returned)

    def visit(stmt: Stmt) -> _Completion:
        if isinstance(stmt, BlockStmt):
            result = _Completion(VoidType())
            for child in stmt.statements:
                if result.normal is None:
                    break
                result = result.followed_by(visit(child))
            return result
        if isinstance(stmt, ReturnStmt):
            return _Completion(returned=values.get(id(stmt), AnyType()))
        if isinstance(stmt, ThrowStmt):
            return _Completion()
        if isinstance(stmt, LoopControlStmt):
            return _Completion(
                breaks=stmt.operation == "break", continues=stmt.operation == "continue"
            )
        if isinstance(stmt, IfStmt):
            condition = stmt.condition
            else_block = stmt.else_block
            if isinstance(condition, BoolLiteral):
                if condition.value:
                    return visit(stmt.then_block)
                return visit(else_block) if else_block else _Completion(VoidType())
            alternative = visit(else_block) if else_block else _Completion(VoidType())
            return visit(stmt.then_block).either(alternative)
        if isinstance(stmt, MatchStmt):
            result = _Completion()
            for _, branch in stmt.cases:
                result = result.either(visit(branch))
            return result
        if isinstance(stmt, SpillageStmt):
            result = visit(stmt.body)
            if stmt.handlers:
                _, handler = stmt.handlers[0]
                result = result.either(visit(handler))
            return result
        if isinstance(stmt, CleanupStmt):
            finalizer = visit(stmt.finalizer)
            if finalizer.normal is None:
                return finalizer
            protected = visit(stmt.body)
            return _Completion(
                protected.normal,
                _merge(protected.returned, finalizer.returned),
                protected.breaks or finalizer.breaks,
                protected.continues or finalizer.continues,
            )
        if isinstance(stmt, (WhileStmt, CStyleForStmt)):
            condition = stmt.condition
            if isinstance(condition, BoolLiteral) and not condition.value:
                result = _Completion(VoidType())
            else:
                variable_condition = not isinstance(condition, BoolLiteral)
                result = loop(
                    stmt.body,
                    can_skip=variable_condition,
                    can_finish=variable_condition,
                    update=stmt.update if isinstance(stmt, CStyleForStmt) else None,
                )
            if isinstance(stmt, CStyleForStmt):
                initial = visit(stmt.initializer)
                if initial.normal is None:
                    return initial
                return initial.followed_by(result)
            return result
        if isinstance(stmt, TimesStmt):
            if isinstance(stmt.count, IntLiteral):
                if stmt.count.value <= 0:
                    return _Completion(VoidType())
                return loop(stmt.body, can_skip=False, can_finish=True)
            return loop(stmt.body, can_skip=True, can_finish=True)
        if isinstance(stmt, ForStmt):
            return loop(stmt.body, can_skip=True, can_finish=True)
        if isinstance(stmt, (VariableDecl, PourStmt, SymbolStmt)):
            return _Completion(VoidType())
        if isinstance(stmt, (ExprStmt, AssignStmt, CascadeCall)):
            return _Completion(values.get(id(stmt), AnyType()))
        # Foreign or declaration statements may yield host-dependent values.
        # A checker without evidence for their completion stays gradual.
        return _Completion(AnyType())

    result = visit(body)
    return _merge(result.normal, result.returned) or AnyType()

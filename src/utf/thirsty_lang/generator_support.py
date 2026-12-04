"""The statement paths on which a generator body can suspend."""

from dataclasses import fields

from utf.thirsty_lang.ast import (
    BlockStmt,
    ClassDecl,
    CleanupStmt,
    CStyleForStmt,
    ForStmt,
    FunctionDecl,
    GovernedFunctionDecl,
    IfStmt,
    LoopControlStmt,
    MatchStmt,
    MorphDef,
    ReturnStmt,
    SpillageStmt,
    Stmt,
    TimesStmt,
    WhileStmt,
    YieldStmt,
)

_CALLABLES = (ClassDecl, FunctionDecl, GovernedFunctionDecl, MorphDef)
_SUSPENDABLE = (
    BlockStmt,
    CStyleForStmt,
    ForStmt,
    IfStmt,
    MatchStmt,
    SpillageStmt,
    TimesStmt,
    WhileStmt,
)

_LOOPS = (CStyleForStmt, ForStmt, TimesStmt, WhileStmt)


def _check_finalizer(node: object, loop_depth: int = 0) -> None:
    if isinstance(node, (list, tuple)):
        for child in node:
            _check_finalizer(child, loop_depth)
    elif isinstance(node, Stmt) and not isinstance(node, _CALLABLES):
        if isinstance(node, LoopControlStmt) and loop_depth == 0:
            raise ValueError("Generator cleanup cannot transfer to an enclosing loop")
        inner_depth = loop_depth + isinstance(node, _LOOPS)
        for field in fields(node):
            if field.name != "span":
                _check_finalizer(getattr(node, field.name), inner_depth)


def generator_paths(body: Stmt) -> set[int]:
    """Find suspensions without crossing into nested callable bodies."""
    paths: set[int] = set()
    visits = 0

    def visit(node: object, depth: int = 0) -> bool:
        nonlocal visits
        visits += 1
        if visits > 5000 or depth > 64:
            raise ValueError("Generator statement analysis limit exceeded")
        if isinstance(node, CleanupStmt):
            suspends = visit(node.body, depth + 1)
            if visit(node.finalizer, depth + 1):
                raise ValueError("yield cannot suspend inside a cleanup finalizer")
            if suspends:
                _check_finalizer(node.finalizer)
                paths.add(id(node))
            return suspends
        if isinstance(node, (list, tuple)):
            children = iter(node)
        elif isinstance(node, Stmt) and not isinstance(node, _CALLABLES):
            children = (
                getattr(node, field.name)
                for field in fields(node)
                if field.name != "span"
            )
        else:
            return False
        if isinstance(node, ReturnStmt) and node.value is not None:
            raise ValueError("Use yield for an item and bare return to end a generator")
        suspends = isinstance(node, YieldStmt)
        # Visit every sibling, including unreachable or later yields.
        for child in children:
            if visit(child, depth + 1):
                suspends = True
        if suspends and isinstance(node, Stmt):
            if not isinstance(node, (YieldStmt, *_SUSPENDABLE)):
                raise ValueError(f"yield cannot suspend inside {type(node).__name__}")
            paths.add(id(node))
        return suspends

    visit(body)
    return paths

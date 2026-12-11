"""Resume statements without leaving a guest environment installed between pulls."""

from collections.abc import Generator
from typing import TYPE_CHECKING

from utf.thirsty_lang.ast import (
    BlockStmt,
    CleanupStmt,
    CStyleForStmt,
    ForStmt,
    IfStmt,
    MatchStmt,
    SpillageStmt,
    Stmt,
    TimesStmt,
    WhileStmt,
    YieldStmt,
)
from utf.thirsty_lang.execution import ExecutionError
from utf.thirsty_lang.generator_cursor import (
    FinishTraversal,
    GeneratorState,
    managed_iteration,
)

if TYPE_CHECKING:
    from utf.thirsty_lang.interpreter import Environment, Interpreter


def generator_body(
    host: "Interpreter",
    body: Stmt,
    scope: "Environment",
    suspensions: set[int],
    state: GeneratorState,
) -> Generator[object, None, None]:
    from utf.thirsty_lang.interpreter import (
        GovernanceViolation,
        ReturnException,
        SpillageException,
        _LoopTransfer,
    )

    def at(env, operation, node):
        previous = host.env
        host.env = env
        try:
            return operation(node)
        finally:
            host.env = previous

    def conditional_loop(env, condition, loop_body, update=None):
        while at(env, host._evaluate, condition):
            try:
                yield from resume(loop_body, env)
            except _LoopTransfer as transfer:
                if transfer.operation == "break":
                    return
            if update is not None:
                at(env, host._execute, update)

    def resume(node, env):
        if id(node) not in suspensions:
            at(env, host._execute, node)
            return

        host._execution_domain.checkpoint(step=True)
        if isinstance(node, YieldStmt):
            yield at(env, host._evaluate, node.value)
        elif isinstance(node, BlockStmt):
            nested = env.enter_scope()
            for child in node.statements:
                yield from resume(child, nested)
        elif isinstance(node, IfStmt):
            branch = (
                node.then_block
                if at(env, host._evaluate, node.condition)
                else node.else_block
            )
            if branch is not None:
                yield from resume(branch, env)
        elif isinstance(node, MatchStmt):
            branch, scope = at(env, host._match_branch, node)
            yield from resume(branch, scope)
        elif isinstance(node, WhileStmt):
            yield from conditional_loop(env, node.condition, node.body)
        elif isinstance(node, CStyleForStmt):
            header = env.enter_scope()
            at(header, host._execute, node.initializer)
            yield from conditional_loop(header, node.condition, node.body, node.update)
        elif isinstance(node, ForStmt):
            source = host._iteration_source(at(env, host._evaluate, node.iterable))
            with managed_iteration(source) as cursor:
                for item in cursor:
                    nested = env.enter_scope()
                    nested.define(node.variable.name, item, is_mut=False)
                    try:
                        yield from resume(node.body, nested)
                    except _LoopTransfer as transfer:
                        if transfer.operation == "break":
                            return
        elif isinstance(node, TimesStmt):
            for _ in range(int(at(env, host._evaluate, node.count))):
                try:
                    yield from resume(node.body, env)
                except _LoopTransfer as transfer:
                    if transfer.operation == "break":
                        return
        elif isinstance(node, SpillageStmt):
            try:
                yield from resume(node.body, env)
            except (
                ReturnException,
                _LoopTransfer,
                GovernanceViolation,
                ExecutionError,
            ):
                raise
            except Exception as error:
                if state.closing or not node.handlers:
                    raise
                name, handler = node.handlers[0]
                if name is not None:
                    env = env.enter_scope()
                    value = (
                        error.value if isinstance(error, SpillageException) else error
                    )
                    env.define(name, value, is_mut=False)
                yield from resume(handler, env)
        elif isinstance(node, CleanupStmt):
            terminal = False
            try:
                yield from resume(node.body, env)
            except (GovernanceViolation, ExecutionError, GeneratorExit):
                terminal = True
                raise
            finally:
                if not terminal:
                    at(env, host._execute, node.finalizer)
        else:
            raise ExecutionError("Unsupported generator suspension")

    try:
        yield from resume(body, scope)
    except (FinishTraversal, ReturnException):
        return

"""Static effect and information-flow bounds of the sealed shield profile."""

from dataclasses import dataclass
from typing import TypeGuard

from utf.thirsty_lang.ast import (
    BinaryOp,
    BlockStmt,
    CallExpr,
    Expr,
    ExprStmt,
    Identifier,
    IntLiteral,
    PourStmt,
    Program,
    SecurityBlock,
    Stmt,
    StringLiteral,
    UnaryOp,
    VariableDecl,
)
from utf.thirsty_lang.shield import _valid_release_name
from utf.thirsty_lang.shield_reports import ReportSelectors
from utf.thirsty_lang.token import TokenType


class ShieldProfileError(ValueError):
    def __init__(self, node, message: str):
        super().__init__(message)
        self.span = node.span


def module_shield(program: Program) -> SecurityBlock | None:
    """M1 is a sealed module. Other placements remain unsupported."""
    if (
        not program.parse_failed
        and program.header
        and program.header.mode == "governed"
        and len(program.stmts) == 1
        and type(program.stmts[0]) is SecurityBlock
        and program.stmts[0].block_type == "shield"
    ):
        return program.stmts[0]
    return None


def _local_integer(expr, names: set[str], depth: int = 0) -> bool:
    if depth > 8:
        return False
    if type(expr) is IntLiteral:
        return type(expr.value) is int and expr.value.bit_length() <= 64
    if type(expr) is Identifier:
        return expr.name in names
    if type(expr) is UnaryOp and expr.op is TokenType.MINUS:
        return _local_integer(expr.operand, names, depth + 1)
    return (
        type(expr) is BinaryOp
        and expr.op in (TokenType.PLUS, TokenType.MINUS)
        and _local_integer(expr.left, names, depth + 1)
        and _local_integer(expr.right, names, depth + 1)
    )


def public_record(stmt: PourStmt) -> str:
    from utf.thirsty_lang.shield import MAX_RECORD_BYTES

    if type(stmt.value) is not StringLiteral or type(stmt.value.value) is not str:
        raise ShieldProfileError(
            stmt, "shield stdout requires a fixed public string literal"
        )
    text = stmt.value.value
    try:
        if (
            len(text) >= MAX_RECORD_BYTES
            or len(text.encode("utf-8")) + 1 > MAX_RECORD_BYTES
        ):
            raise ShieldProfileError(
                stmt, "shield stdout record exceeds the byte limit"
            )
    except UnicodeEncodeError as error:
        raise ShieldProfileError(stmt, "invalid UTF-8 shield record") from error
    return text


@dataclass(frozen=True, slots=True)
class ShieldBody:
    statements: tuple[Stmt, ...]
    releases: dict[int, tuple[str, str]]
    reports: dict[int, ReportSelectors]
    file_reads: dict[int, str]
    file_releases: dict[int, tuple[str, str]]


def _call_named(expr: Expr | None, name: str, arity: int) -> TypeGuard[CallExpr]:
    return (
        type(expr) is CallExpr
        and type(expr.callee) is Identifier
        and expr.callee.name == name
        and len(expr.args) == arity
        and not expr.arg_names
    )


def _selector(expr: Expr) -> str | None:
    if type(expr) is StringLiteral and _valid_release_name(expr.value):
        return expr.value
    return None


def checked_body(block: SecurityBlock) -> ShieldBody:
    """Erase opaque references and resolve the only allowed uses at check time."""
    if type(block.body) is not BlockStmt or len(block.body.statements) > 64:
        raise ShieldProfileError(
            block, "shield requires a block of at most 64 statements"
        )
    names: set[str] = set()
    protected: dict[str, tuple[str, bool]] = {}
    statements: list[Stmt] = []
    releases: dict[int, tuple[str, str]] = {}
    reports: dict[int, ReportSelectors] = {}
    file_reads: dict[int, str] = {}
    file_releases: dict[int, tuple[str, str]] = {}
    for stmt in block.body.statements:
        if type(stmt) is VariableDecl:
            if (
                stmt.is_mut
                or stmt.name in ("surrender", "__error__")
                or len(stmt.name) > 128
                or stmt.name in names
                or stmt.name in protected
            ):
                raise ShieldProfileError(
                    stmt, "shield local requires a fresh immutable binding"
                )
            initializer = stmt.init_expr
            binding = None
            if _call_named(initializer, "sealed_input", 1):
                selector = _selector(initializer.args[0])
                if selector is None:
                    raise ShieldProfileError(
                        stmt, "sealed_input requires a literal input name"
                    )
                binding = (selector, False)
            elif _call_named(initializer, "sealed_file", 1):
                selector = _selector(initializer.args[0])
                if selector is None or file_reads:
                    raise ShieldProfileError(
                        stmt, "shield requires one literal sealed_file binding"
                    )
                binding = (selector, True)
                file_reads[id(stmt)] = selector
                statements.append(stmt)
            elif type(initializer) is Identifier:
                binding = protected.get(initializer.name)
            if binding is not None:
                if stmt.var_type is not None:
                    raise ShieldProfileError(
                        stmt, "opaque shield input bindings take no annotation"
                    )
                protected[stmt.name] = binding
                continue
            if stmt.var_type not in (None, "Int") or not _local_integer(
                initializer, names
            ):
                raise ShieldProfileError(
                    stmt,
                    "shield local requires a fresh immutable Int and a bounded local integer expression",
                )
            names.add(stmt.name)
        elif type(stmt) is PourStmt:
            public_record(stmt)
        elif type(stmt) is ExprStmt and _call_named(stmt.expr, "release_to", 2):
            recipient = _selector(stmt.expr.args[0])
            reference = stmt.expr.args[1]
            binding = (
                protected.get(reference.name) if type(reference) is Identifier else None
            )
            if recipient is None or recipient == "stdout" or binding is None:
                raise ShieldProfileError(
                    stmt,
                    "release_to requires a literal recipient and an opaque shield input",
                )
            name, is_file = binding
            effects = file_releases if is_file else releases
            effects[id(stmt)] = (name, recipient)
        elif type(stmt) is ExprStmt and _call_named(stmt.expr, "report_peer", 4):
            fields = [
                arg.value if type(arg) is StringLiteral else None
                for arg in stmt.expr.args
            ]
            try:
                reports[id(stmt)] = ReportSelectors.from_fields(fields)
            except ValueError as exc:
                raise ShieldProfileError(stmt, str(exc)) from exc
        elif type(stmt) is ExprStmt and _call_named(stmt.expr, "surrender", 0):
            pass
        else:
            raise ShieldProfileError(
                stmt, "operation outside the stdout shield effect bound"
            )
        statements.append(stmt)
    return ShieldBody(tuple(statements), releases, reports, file_reads, file_releases)

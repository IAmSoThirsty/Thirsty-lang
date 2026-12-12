"""
Thirsty-Lang AST-based Code Formatter
Pretty-prints Thirsty-Lang AST nodes with proper indentation and canonical style.
"""

from bisect import bisect_left
from dataclasses import fields, is_dataclass

from utf.thirsty_lang.ast import (
    ArmorExpr,
    ArrayLiteral,
    AssignStmt,
    BinaryOp,
    BlockStmt,
    BoolLiteral,
    CallExpr,
    CascadeCall,
    ClassDecl,
    CleanupStmt,
    CombineExpr,
    CondenseExpr,
    CStyleForStmt,
    DefendStrat,
    DictComprehension,
    DictLiteral,
    DripExpr,
    EnumDecl,
    ErrorLiteral,
    EvaporateExpr,
    Expr,
    ExprStmt,
    FloatLiteral,
    FloodExpr,
    ForStmt,
    FunctionDecl,
    GeneratorDecl,
    GeneratorExpr,
    GovernedFunctionDecl,
    GuardExpr,
    Identifier,
    IfStmt,
    ImportStmt,
    InterfaceDecl,
    IntLiteral,
    IterableFountainDecl,
    LambdaExpr,
    LoopControlStmt,
    MatchStmt,
    MemberAccess,
    ModuleHeader,
    MorphDef,
    NewExpr,
    NoneLiteral,
    PipeExpr,
    PipelineExpr,
    PourStmt,
    Program,
    QuenchedLiteral,
    ReservoirComprehension,
    ResultLiteral,
    ReturnStmt,
    SanitizeExpr,
    SecurityBlock,
    SetComprehension,
    ShadowThirstMutation,
    SipStmt,
    SliceExpr,
    SpillageStmt,
    Stmt,
    StringLiteral,
    StructDecl,
    Subscript,
    SymbolExpr,
    SymbolStmt,
    ThrowStmt,
    TimesStmt,
    TypeAliasDecl,
    TypeTest,
    UnaryOp,
    VariableDecl,
    WhileStmt,
    YieldStmt,
    comprehension_clauses,
)
from utf.thirsty_lang.diagnostics import DiagnosticBundle
from utf.thirsty_lang.effect_bounds import format_effects
from utf.thirsty_lang.frontend import parse_source
from utf.thirsty_lang.lexer import SourceLayout
from utf.thirsty_lang.token import Token, TokenType

INDENT = "    "


def format_program(node: Program) -> str:
    """Format an entire program."""
    if getattr(node, "parse_failed", False):
        raise ValueError("module failed to parse; refusing to format recovered source")
    parts = []
    if node.header:
        parts.append(format_module_header(node.header))
        parts.append("")
    parts.extend(_format_statements(node.stmts, 0))
    return "\n".join(parts)


def _format_statements(statements: list, indent: int) -> list[str]:
    """Keep statement boundaries when newlines alone cannot terminate an expr."""
    parts = [format_stmt(stmt, indent) for stmt in statements]
    for index, stmt in enumerate(statements):
        if isinstance(stmt, ReturnStmt) and stmt.value is None:
            parts[index] = parts[index].rstrip() + ";"
            continue
        if index + 1 == len(parts):
            break
        # '[' and '(' can continue an expression as indexing/calling; '-' can
        # become subtraction. Only statement forms that consume a terminator
        # may receive one (direct cascade/block forms do not).
        if isinstance(
            stmt,
            (
                VariableDecl,
                AssignStmt,
                ExprStmt,
                ReturnStmt,
                PourStmt,
                SipStmt,
                ThrowStmt,
                YieldStmt,
            ),
        ) and parts[index + 1].lstrip().startswith(("[", "(", "-")):
            parts[index] += ";"
    return parts


def format_module_header(node: ModuleHeader) -> str:
    return f"module {node.name}: {node.mode}"


def format_stmt(node: Stmt, indent: int = 0) -> str:
    """Format a statement node."""
    prefix = INDENT * indent

    if isinstance(node, BlockStmt):
        body = format_block(node, indent + 1)
        return f"{prefix}{{\n{body}\n{prefix}}}"

    elif isinstance(node, VariableDecl):
        mut = "mut " if node.is_mut else ""
        var_type = f": {node.var_type}" if node.var_type else ""
        init = f" = {format_expr(node.init_expr, 0)}" if node.init_expr else ""
        return f"{prefix}drink {mut}{node.name}{var_type}{init}"

    elif isinstance(node, FunctionDecl):
        params = _format_parameters(node.params, node.defaults)
        ret = f" -> {node.return_type}" if node.return_type else ""
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        keyword = "glass*" if isinstance(node, GeneratorDecl) else "glass"
        return f"{prefix}{keyword} {node.name}({params}){ret}{format_effects(node.effects)} {{\n{body}\n{prefix}}}"

    elif isinstance(node, ClassDecl):
        methods = "\n".join(format_stmt(m, indent + 1) for m in node.methods)

        def _fmt_field(spec):
            n, t = spec[0], spec[1]
            default = spec[2] if len(spec) > 2 else None
            annotation = f": {t}" if t else ""
            line = f"{INDENT * (indent + 1)}drink {n}{annotation}"
            if default is not None:
                line += f" = {format_expr(default)}"
            return line

        fields_str = "\n".join(_fmt_field(f) for f in node.fields)
        body_parts = [p for p in [fields_str, methods] if p]
        body = "\n".join(body_parts)
        protocol = (
            " implements Iterable" if isinstance(node, IterableFountainDecl) else ""
        )
        return f"{prefix}fountain {node.name}{protocol} {{\n{body}\n{prefix}}}"

    elif isinstance(node, IfStmt):
        cond = format_expr(node.condition, 0)
        then_block = (
            format_block(node.then_block, indent + 1)
            if isinstance(node.then_block, BlockStmt)
            else format_stmt(node.then_block, indent + 1)
        )
        result = f"{prefix}thirsty ({cond}) {{\n{then_block}\n{prefix}}}"
        if node.else_block:
            if isinstance(node.else_block, IfStmt):
                result += f" hydrated {format_else_if(node.else_block, indent)}"
            else:
                else_block = (
                    format_block(node.else_block, indent + 1)
                    if isinstance(node.else_block, BlockStmt)
                    else format_stmt(node.else_block, indent + 1)
                )
                result += f" hydrated {{\n{else_block}\n{prefix}}}"
        return result

    elif isinstance(node, MatchStmt):
        subject = format_expr(node.subject)
        constructor = format_expr(node.constructor)
        arm_prefix = INDENT * (indent + 1)
        arms = []
        for label, case_body in node.cases:
            pattern = label
            if label in node.bindings:
                pattern += f"({', '.join(node.bindings[label])})"
            arms.append(
                f"{arm_prefix}case {pattern} {{\n{format_block(case_body, indent + 2)}\n{arm_prefix}}}"
            )
        body = "\n".join(arms)
        return f"{prefix}match ({subject}) as {constructor} {{\n{body}\n{prefix}}}"

    elif isinstance(node, WhileStmt):
        cond = format_expr(node.condition, 0)
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        return f"{prefix}refill ({cond}) {{\n{body}\n{prefix}}}"

    elif isinstance(node, CStyleForStmt):
        init = format_stmt(node.initializer)
        condition = format_expr(node.condition)
        update = format_stmt(node.update)
        body = format_block(node.body, indent + 1)
        return f"{prefix}refill ({init}; {condition}; {update}) {{\n{body}\n{prefix}}}"

    elif isinstance(node, LoopControlStmt):
        return f"{prefix}{node.operation};"

    elif isinstance(node, ForStmt):
        var = (
            node.variable.name
            if isinstance(node.variable, Identifier)
            else str(node.variable)
        )
        iterable = format_expr(node.iterable, 0)
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        return f"{prefix}refill ({var} in {iterable}) {{\n{body}\n{prefix}}}"

    elif isinstance(node, TimesStmt):
        count = format_expr(node.count, 0)
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        return f"{prefix}times {count} {{\n{body}\n{prefix}}}"

    elif isinstance(node, ReturnStmt):
        val = format_expr(node.value, 0) if node.value else ""
        return f"{prefix}return {val}"

    elif isinstance(node, YieldStmt):
        return f"{prefix}yield {format_expr(node.value, 0)}"

    elif isinstance(node, PourStmt):
        val = format_expr(node.value, 0)
        return f"{prefix}pour {val}"

    elif isinstance(node, SipStmt):
        target = f" {format_expr(node.target, 0)}" if node.target else ""
        return f"{prefix}sip{target}"

    elif isinstance(node, AssignStmt):
        target = _format_expression_at_statement_start(node.target)
        value = format_expr(node.value, 0)
        return f"{prefix}{target} = {value}"

    elif isinstance(node, SymbolStmt):
        return f"{prefix}symbol {node.symbol_name}"

    elif isinstance(node, ImportStmt):
        alias = f" as {node.alias}" if node.alias else ""
        return f"{prefix}import '{node.module_path}'{alias}"

    elif isinstance(node, ExprStmt):
        return f"{prefix}{_format_expression_at_statement_start(node.expr)}"

    elif isinstance(node, SecurityBlock):
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        return f"{prefix}{node.block_type} {{\n{body}\n{prefix}}}"

    elif isinstance(node, SpillageStmt):
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        handlers_str = ""
        for error_type, handler in node.handlers:
            h = (
                format_block(handler, indent + 2)
                if isinstance(handler, BlockStmt)
                else format_stmt(handler, indent + 2)
            )
            binding = f" ({error_type})" if error_type else ""
            handlers_str += f"\n{prefix}error{binding} {{\n{h}\n{prefix}}}"
        return f"{prefix}spillage {{\n{body}\n{prefix}}}{handlers_str}"

    elif isinstance(node, CleanupStmt):
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        finalizer = (
            format_block(node.finalizer, indent + 1)
            if isinstance(node.finalizer, BlockStmt)
            else format_stmt(node.finalizer, indent + 1)
        )
        return f"{prefix}cleanup {{\n{body}\n{prefix}}} finally {{\n{finalizer}\n{prefix}}}"

    elif isinstance(node, ThrowStmt):
        val = format_expr(node.value, 0)
        return f"{prefix}throw {val}"

    elif isinstance(node, CascadeCall):
        return f"{prefix}{format_expr(node, 0)}"

    elif isinstance(node, GovernedFunctionDecl):
        params = _format_parameters(node.params, node.defaults)
        ret = f" -> {node.return_type}" if node.return_type else ""
        clauses = format_effects(node.effects)
        if node.requires_annotation:
            clauses += f" requires {node.requires_annotation}"
        if node.ensures_annotation:
            clauses += f" ensures {node.ensures_annotation}"
        if node.invariant_annotation:
            clauses += f" invariant {node.invariant_annotation}"
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        return (
            f"{prefix}glass {node.name}({params}){ret}{clauses} {{\n{body}\n{prefix}}}"
        )

    elif isinstance(node, MorphDef):
        params = _format_parameters(node.params, node.defaults)
        body = (
            format_block(node.body, indent + 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, indent + 1)
        )
        return f"{prefix}morph {node.name}({params}) {{\n{body}\n{prefix}}}"

    elif isinstance(node, DefendStrat):
        actions_str = "; ".join(format_expr(action) for action in node.actions)
        policy = f"({node.policy})" if node.policy else ""
        return f"{prefix}defend {node.name}{policy} {{ {actions_str} }}"

    elif isinstance(node, TypeAliasDecl):
        parameters = f"[{', '.join(node.parameters)}]" if node.parameters else ""
        return f"{prefix}type {node.name}{parameters} = {node.target};"
    elif isinstance(node, EnumDecl):
        variants = []
        for label in node.variants:
            fields = node.payloads.get(label)
            if fields:
                label += (
                    "(" + ", ".join(f"{n}: {t}" if t else n for n, t in fields) + ")"
                )
            variants.append(label)
        variants_str = ", ".join(variants)
        return f"{prefix}enum {node.name} {{ {variants_str} }}"

    elif isinstance(node, StructDecl):
        fields_str = "; ".join(f"{n}: {t}" if t else n for n, t in node.fields)
        return f"{prefix}struct {node.name} {{ {fields_str} }}"

    elif isinstance(node, InterfaceDecl):
        method_lines = []
        for name, method_params, return_type in node.methods:
            parameters = ", ".join(f"{n}: {t}" if t else n for n, t in method_params)
            result_type = f" -> {return_type}" if return_type else ""
            method_lines.append(f"{name}({parameters}){result_type}")
        return f"{prefix}interface {node.name} {{ {'; '.join(method_lines)} }}"

    elif isinstance(node, ShadowThirstMutation):
        shadow = (
            format_block(node.shadow_block, indent + 2) if node.shadow_block else ""
        )
        invariant = (
            format_block(node.invariant_block, indent + 2)
            if node.invariant_block
            else ""
        )
        canonical = (
            format_block(node.canonical_block, indent + 2)
            if node.canonical_block
            else ""
        )
        parts = []
        if shadow:
            parts.append(
                f"{INDENT * (indent + 1)}shadow {{\n{shadow}\n{INDENT * (indent + 1)}}}"
            )
        if invariant:
            parts.append(
                f"{INDENT * (indent + 1)}invariant {{\n{invariant}\n{INDENT * (indent + 1)}}}"
            )
        if canonical:
            parts.append(
                f"{INDENT * (indent + 1)}canonical {{\n{canonical}\n{INDENT * (indent + 1)}}}"
            )
        body = "\n".join(parts)
        return f"{prefix}mutation {node.name} {{\n{body}\n{prefix}}}"

    return f"{prefix}(unknown node: {type(node).__name__})"


def format_block(node: BlockStmt, indent: int = 0) -> str:
    """Format a block statement."""
    return "\n".join(_format_statements(node.statements, indent))


def format_else_if(node: IfStmt, indent: int = 0) -> str:
    """Format an else-if chain."""
    prefix = INDENT * indent
    cond = format_expr(node.condition, 0)
    then_block = (
        format_block(node.then_block, indent + 1)
        if isinstance(node.then_block, BlockStmt)
        else format_stmt(node.then_block, indent + 1)
    )
    result = f"thirsty ({cond}) {{\n{then_block}\n{prefix}}}"
    if node.else_block:
        if isinstance(node.else_block, IfStmt):
            result += f" hydrated {format_else_if(node.else_block, indent)}"
        else:
            else_block = (
                format_block(node.else_block, indent + 1)
                if isinstance(node.else_block, BlockStmt)
                else format_stmt(node.else_block, indent + 1)
            )
            result += f" hydrated {{\n{else_block}\n{prefix}}}"
    return result


def _format_parameters(params: list, defaults: tuple[Expr, ...]) -> str:
    rendered = [
        f"{name}: {annotation}" if annotation else name for name, annotation in params
    ]
    for index, default in enumerate(defaults, len(params) - len(defaults)):
        rendered[index] += f" = {format_expr(default, 0)}"
    return ", ".join(rendered)


def _format_arguments(args: list[Expr], names: tuple[str, ...]) -> str:
    rendered = [format_expr(arg, 0) for arg in args]
    first_named = len(args) - len(names)
    for index, name in enumerate(names, first_named):
        rendered[index] = f"{name}: {rendered[index]}"
    return ", ".join(rendered)


def _format_expression_at_statement_start(node: Expr) -> str:
    expression = format_expr(node)
    # A leading brace starts a block in statement position.
    if (
        expression.startswith("{")
        or isinstance(node, CascadeCall)
        or (isinstance(node, Identifier) and node.name in ("break", "continue"))
    ):
        return f"({expression})"
    return expression


def format_expr(node: Expr, precedence: int = 0) -> str:
    """Format an expression node with optional parenthesization."""
    if isinstance(node, LambdaExpr):
        params = _format_parameters(node.params, node.defaults)
        ret = f" -> {node.return_type}" if node.return_type else ""
        body = (
            format_block(node.body, 1)
            if isinstance(node.body, BlockStmt)
            else format_stmt(node.body, 1)
        )
        if isinstance(node, GeneratorExpr):
            return f"glass*({params}){ret}{format_effects(node.effects)} {{\n{body}\n}}"
        return f"glass({params}){ret} {{\n{body}\n}}"
    if isinstance(node, Subscript):
        return f"{format_expr(node.obj, 9)}[{format_expr(node.index, 0)}]"
    if isinstance(node, SliceExpr):
        bounds = [node.start, node.stop]
        if node.step is not None:
            bounds.append(node.step)
        content = ":".join(
            format_expr(bound, 0) if bound is not None else "" for bound in bounds
        )
        return f"{format_expr(node.obj, 9)}[{content}]"
    if isinstance(node, IntLiteral):
        return str(node.value)

    elif isinstance(node, FloatLiteral):
        return str(node.value)

    elif isinstance(node, StringLiteral):
        escaped = (
            node.value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\t", "\\t")
        )
        return f'"{escaped}"'

    elif isinstance(node, BoolLiteral):
        return "true" if node.value else "false"

    elif isinstance(node, NoneLiteral):
        return "none"

    elif isinstance(node, ErrorLiteral):
        return f"error({node.value})"

    elif isinstance(node, QuenchedLiteral):
        val = format_expr(node.value, 0) if node.value else "none"
        return f"quenched({val})"

    elif isinstance(node, ResultLiteral):
        variant = "ok" if node.is_ok else "err"
        return f"result {variant}({format_expr(node.value, 0)})"

    elif isinstance(node, Identifier):
        return node.name

    elif isinstance(node, TypeTest):
        # The contextual operator must stay on the same source line as its value.
        result = f"{format_expr(node.value, 5)} is {node.annotation}"
        return f"({result})" if precedence > 5 else result

    elif isinstance(node, BinaryOp):
        prec_map = {
            TokenType.OR: 3,
            TokenType.AND: 4,
            TokenType.EQEQ: 5,
            TokenType.NE: 5,
            TokenType.LT: 5,
            TokenType.GT: 5,
            TokenType.LE: 5,
            TokenType.GE: 5,
            TokenType.PLUS: 6,
            TokenType.MINUS: 6,
            TokenType.STAR: 7,
            TokenType.SLASH: 7,
            TokenType.PERCENT: 7,
        }
        op_prec = prec_map.get(node.op, 0)
        op_str = {
            TokenType.PLUS: " + ",
            TokenType.MINUS: " - ",
            TokenType.STAR: " * ",
            TokenType.SLASH: " / ",
            TokenType.PERCENT: " % ",
            TokenType.EQEQ: " == ",
            TokenType.NE: " != ",
            TokenType.LT: " < ",
            TokenType.GT: " > ",
            TokenType.LE: " <= ",
            TokenType.GE: " >= ",
            TokenType.AND: " and ",
            TokenType.OR: " or ",
        }.get(node.op, f" {node.op.name.lower()} ")
        left = format_expr(node.left, op_prec)
        right = format_expr(node.right, op_prec + 1)
        result = f"{left}{op_str}{right}"
        if precedence > op_prec:
            result = f"({result})"
        return result

    elif isinstance(node, UnaryOp):
        op_str = "-" if node.op == TokenType.MINUS else "not "
        operator_precedence = 8 if node.op == TokenType.MINUS else 4
        operand = format_expr(node.operand, operator_precedence + 1)
        result = f"{op_str}{operand}"
        if precedence > operator_precedence:
            result = f"({result})"
        return result

    elif isinstance(node, CascadeCall):
        result = f"cascade {format_expr(node.expr, 0)}"
        # A cascade consumes a full expression. Keep outer operators outside it.
        return f"({result})" if precedence > 0 else result

    elif isinstance(node, CallExpr):
        callee = format_expr(node.callee, 9)
        return f"{callee}({_format_arguments(node.args, node.arg_names)})"

    elif isinstance(node, (PipeExpr, PipelineExpr, CombineExpr)):
        left_operand, right_operand = node.left, node.right
        if isinstance(node, PipeExpr):
            operator, op_prec = "|", 2
        elif isinstance(node, PipelineExpr):
            operator, op_prec = "->", 8
        else:
            operator, op_prec = ("^" if node.op == "^" else "||"), 8
        left = format_expr(left_operand, op_prec)
        right = format_expr(right_operand, op_prec + 1)
        result = f"{left} {operator} {right}"
        return f"({result})" if precedence > op_prec else result

    elif isinstance(node, GuardExpr):
        expr = format_expr(node.expr)
        cond = format_expr(node.condition)
        result = f"thirst {expr} quench {cond}"
        # quench consumes a full condition; keep enclosing operators outside it.
        return f"({result})" if precedence > 0 else result

    elif isinstance(node, ArrayLiteral):
        return "[" + ", ".join(format_expr(e, 0) for e in node.elements) + "]"

    elif isinstance(
        node, (ReservoirComprehension, SetComprehension, DictComprehension)
    ):
        parts = []
        for clause in comprehension_clauses(node):
            iterable = format_expr(clause.iterable, 0)
            condition = (
                f" thirsty {format_expr(clause.condition, 0)}"
                if clause.condition is not None
                else ""
            )
            parts.append(f"for {clause.variable} in {iterable}{condition}")
        clauses = " ".join(parts)
        if isinstance(node, ReservoirComprehension):
            return f"[{format_expr(node.projection, 0)} {clauses}]"
        if isinstance(node, SetComprehension):
            return f"{{{format_expr(node.projection, 0)} {clauses}}}"
        return f"{{{format_expr(node.key, 0)}: {format_expr(node.value, 0)} {clauses}}}"

    elif isinstance(node, DictLiteral):
        return (
            "{"
            + ", ".join(
                f"{format_expr(k, 0)}: {format_expr(v, 0)}" for k, v in node.items
            )
            + "}"
        )

    elif isinstance(node, MemberAccess):
        return f"{format_expr(node.obj, 9)}.{node.member}"

    elif isinstance(node, FloodExpr):
        target = format_expr(node.target, 0)
        return f"flood({target})"

    elif isinstance(node, DripExpr):
        target = format_expr(node.target, 0)
        return f"drip({target})"

    elif isinstance(node, EvaporateExpr):
        target = format_expr(node.target, 0)
        return f"evaporate({target})"

    elif isinstance(node, CondenseExpr):
        target = format_expr(node.target, 0)
        return f"condense({target})"

    elif isinstance(node, NewExpr):
        return f"new {node.class_name}({_format_arguments(node.args, node.arg_names)})"

    elif isinstance(node, SanitizeExpr):
        return f"sanitize({format_expr(node.expr, 0)})"

    elif isinstance(node, ArmorExpr):
        return f"armor({format_expr(node.expr, 0)})"

    elif isinstance(node, SymbolExpr):
        return f"${node.symbol_name}"

    return f"(unknown expr: {type(node).__name__})"


def format(ast: Program) -> str:
    """Top-level format function. Returns formatted source code string."""
    return format_program(ast) + "\n"


class FormatSafetyError(ValueError):
    """A source rewrite could not preserve valid syntax or its comments."""


def _same_syntax(left: object, right: object) -> bool:
    if type(left) is not type(right):
        return False
    if is_dataclass(left) and not isinstance(left, type):
        return all(
            field.name == "span"
            or _same_syntax(getattr(left, field.name), getattr(right, field.name))
            for field in fields(left)
        )
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(
            _same_syntax(a, b) for a, b in zip(left, right, strict=True)
        )
    if isinstance(left, dict) and isinstance(right, dict):
        return tuple(left) == tuple(right) and all(
            _same_syntax(value, right[key]) for key, value in left.items()
        )
    return bool(left == right)


_OPTIONAL_FORMAT_PUNCTUATION = {TokenType.LPAREN, TokenType.RPAREN, TokenType.SEMICOLON}


def _comment_slots(
    source: str,
    before: SourceLayout,
    source_tokens: list[Token],
    formatted_tokens: list[Token],
) -> dict[int, list[tuple[str, bool]]]:
    # Formatting can add or remove grouping and terminators. Other token
    # kinds must still have a one-to-one ordering before we restore comments.
    original = [token.type for token in source_tokens]
    formatted = [token.type for token in formatted_tokens]
    source_anchors = [
        index
        for index, kind in enumerate(original)
        if kind not in _OPTIONAL_FORMAT_PUNCTUATION
    ]
    formatted_anchors = [
        index
        for index, kind in enumerate(formatted)
        if kind not in _OPTIONAL_FORMAT_PUNCTUATION
    ]
    if [original[i] for i in source_anchors] != [
        formatted[i] for i in formatted_anchors
    ]:
        raise FormatSafetyError("cannot match comment positions in formatted source")

    slots: dict[int, list[tuple[str, bool]]] = {}
    previous_comment_end = 0
    for comment in before.comments:
        index = comment.next_token
        gap = bisect_left(source_anchors, index)
        start = source_anchors[gap - 1] + 1 if gap else 0
        formatted_start = formatted_anchors[gap - 1] + 1 if gap else 0
        end = source_anchors[gap]
        formatted_end = formatted_anchors[gap]
        destination = (
            formatted_end
            if index == end
            else min(formatted_start + index - start, formatted_end)
        )

        preceding_token_end = before.token_offsets[index - 1][1] if index else 0
        preceding_end = max(preceding_token_end, previous_comment_end)
        starts_line = "\n" in source[preceding_end : comment.start]
        slots.setdefault(destination, []).append(
            (source[comment.start : comment.end], starts_line)
        )
        previous_comment_end = comment.end
    return slots


def _insert_comments(
    rendered: str,
    layout: SourceLayout,
    slots: dict[int, list[tuple[str, bool]]],
) -> str:
    chunks = []
    cursor = 0
    offsets = layout.token_offsets
    for index, comments in slots.items():
        left = offsets[index - 1][1] if index else 0
        right = offsets[index][0] if index < len(offsets) else len(rendered)
        chunks.append(rendered[cursor:left])
        columns = rendered[rendered.rfind("\n", 0, right) + 1 : right]
        indent = columns[: len(columns) - len(columns.lstrip(" \t"))]
        ends_line = False
        for number, (comment, starts_line) in enumerate(comments):
            if left or number:
                chunks.append("\n" + indent if ends_line or starts_line else " ")
            chunks.append(comment)
            ends_line = comment.startswith("//")
        gap = rendered[left:right]
        if ends_line and "\n" not in gap:
            gap = "\n" + (indent if index < len(offsets) else "")
        elif not gap and index < len(offsets):
            gap = " "
        chunks.append(gap)
        cursor = right
    chunks.append(rendered[cursor:])
    return "".join(chunks)


def format_source(source: str) -> str:
    """Format source with its comments, validating the structure before returning."""
    original_layout = SourceLayout()
    original, diagnostics, source, original_tokens = parse_source(
        source, layout=original_layout
    )
    if diagnostics or original.parse_failed:
        detail = DiagnosticBundle(diagnostics).format_all()
        raise FormatSafetyError(
            f"refusing to format malformed source\n{detail}".rstrip()
        )

    rendered = format(original)
    layout = SourceLayout()
    reparsed, diagnostics, rendered, tokens = parse_source(rendered, layout=layout)
    if diagnostics or not _same_syntax(original, reparsed):
        raise FormatSafetyError("formatted source would change the parsed program")
    if not original_layout.comments:
        return rendered

    slots = _comment_slots(source, original_layout, original_tokens, tokens)
    restored = _insert_comments(rendered, layout, slots)
    final_layout = SourceLayout()
    final, diagnostics, restored, _ = parse_source(restored, layout=final_layout)
    before = [
        source[comment.start : comment.end] for comment in original_layout.comments
    ]
    after = [restored[comment.start : comment.end] for comment in final_layout.comments]
    if diagnostics or not _same_syntax(original, final) or before != after:
        raise FormatSafetyError(
            "formatted source would change the program or its comments"
        )
    return restored

"""
Thirsty-Lang Recursive Descent Parser
Produces an AST Program from a list of Tokens. Supports error recovery
and "did you mean?" suggestions within edit distance 3.
"""

import json
from collections.abc import Callable
from functools import wraps
from typing import Concatenate, ParamSpec, TypeVar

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
    ComprehensionClause,
    CondenseExpr,
    CStyleForStmt,
    DefendStrat,
    DictComprehension,
    DictLiteral,
    DripExpr,
    EnumDecl,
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
    SymbolStmt,
    ThrowStmt,
    TimesStmt,
    TypeAliasDecl,
    TypeTest,
    UnaryOp,
    VariableDecl,
    WhileStmt,
    YieldStmt,
)
from utf.thirsty_lang.call_arguments import validate_defaults
from utf.thirsty_lang.diagnostics import Diagnostic, make_error
from utf.thirsty_lang.effect_bounds import MAX_EFFECTS, Effect, checked_effects
from utf.thirsty_lang.source_limits import (
    MAX_SOURCE_TOKENS,
    MAX_SYNTAX_DEPTH,
    BoundedDiagnostics,
    SourceLimitError,
    check_ast_bounds,
)
from utf.thirsty_lang.token import KEYWORDS, Token, TokenType


def _edit_distance(s1: str, s2: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if len(s1) < len(s2):
        return _edit_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            cost = 0 if c1 == c2 else 1
            curr.append(min(curr[j] + 1, prev[j + 1] + 1, prev[j] + cost))
        prev = curr
    return prev[-1]


def _nearest_match(name: str, candidates: list[str], max_dist: int = 3) -> list[str]:
    """Find all candidates within edit distance max_dist of name."""
    return [
        c
        for c in candidates
        if abs(len(name) - len(c)) <= max_dist and _edit_distance(name, c) <= max_dist
    ]


P = ParamSpec("P")
T = TypeVar("T")


def _nested_syntax(
    method: Callable[Concatenate["Parser", P], T],
) -> Callable[Concatenate["Parser", P], T]:
    @wraps(method)
    def bounded(self: "Parser", /, *args: P.args, **kwargs: P.kwargs) -> T:
        if self._syntax_depth == MAX_SYNTAX_DEPTH:
            raise SourceLimitError(f"syntax exceeds {MAX_SYNTAX_DEPTH} nesting levels")
        self._syntax_depth += 1
        try:
            return method(self, *args, **kwargs)
        finally:
            self._syntax_depth -= 1

    return bounded


class Parser:
    """Recursive descent parser for Thirsty-Lang."""

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.current = 0
        self._loop_depth = 0
        self._generator_body = False
        self._syntax_depth = 0
        self.errors: list[Diagnostic] = BoundedDiagnostics()

    def parse(self) -> Program:
        """Parse the token stream into a Program AST."""
        try:
            if len(self.tokens) > MAX_SOURCE_TOKENS + 1:
                raise SourceLimitError(f"source exceeds {MAX_SOURCE_TOKENS} tokens")
            if not self.tokens or self.tokens[-1].type != TokenType.EOF:
                span = (1, 1, 1, 1)
                self.errors.append(
                    make_error("E901", span=span, detail="Expected an EOF token")
                )
                return Program(stmts=[], span=span, parse_failed=True)
            self.errors.extend(
                error for token in self.tokens for error in token.lexical_errors
            )
            program = self._parse_program()
            check_ast_bounds(program)
            return program
        except (SourceLimitError, RecursionError) as error:
            detail = (
                str(error)
                if isinstance(error, SourceLimitError)
                else "parser recursion limit"
            )
            span = self._current_span() if self.tokens else (1, 1, 1, 1)
            self.errors = [make_error("E902", span=span, detail=detail)]
            return Program(stmts=[], span=span, parse_failed=True)

    def _parse_program(self) -> Program:
        header = self._parse_module_header()
        stmts = []
        while not self._is_at_end():
            try:
                stmt = self._parse_statement()
                if stmt is not None:
                    stmts.append(stmt)
                else:
                    self._advance()  # Skip unrecognized
            except (SourceLimitError, RecursionError):
                raise
            except Exception as e:
                self.errors.append(
                    make_error("E901", span=self._current_span(), detail=str(e))
                )
                self._synchronize()
        span = self._span_range()
        # Fail closed for governed modules: if parsing produced any errors, the
        # recovered statements cannot be trusted to preserve author intent, so
        # discard them entirely rather than letting recovery smuggle executable
        # statements past a malformed boundary. The interpreter refuses to run a
        # program flagged this way.
        if self.errors and header is not None and header.mode == "governed":
            return Program(stmts=[], header=header, span=span, parse_failed=True)
        return Program(
            stmts=stmts, header=header, span=span, parse_failed=bool(self.errors)
        )

    def _is_at_end(self) -> bool:
        return self._peek().type == TokenType.EOF

    def _peek(self) -> Token:
        return self.tokens[self.current]

    def _previous(self) -> Token:
        return self.tokens[self.current - 1]

    def _advance(self) -> Token:
        if not self._is_at_end():
            self.current += 1
        return self._previous()

    def _check(self, *types: TokenType) -> bool:
        if self._is_at_end():
            return False
        return self._peek().type in types

    def _match(self, *types: TokenType) -> bool:
        for t in types:
            if self._check(t):
                self._advance()
                return True
        return False

    def _expect(
        self, token_type: TokenType, error_code: str = "E901", **kwargs
    ) -> Token:
        if self._check(token_type):
            return self._advance()
        msg = f"Expected {token_type.name} but got {self._peek().type.name}"
        span = self._current_span()
        self.errors.append(make_error(error_code, span=span, detail=msg))
        # Return a synthetic token
        return Token(token_type, "", self._peek().line, self._peek().col)

    def _current_span(self) -> tuple:
        t = self._peek()
        return (t.line, t.col, t.line, t.col + len(t.lexeme))

    def _span_range(self) -> tuple:
        if len(self.tokens) > 1:
            first = self.tokens[0]
            last = self.tokens[-1]
            return (first.line, first.col, last.line, last.col + len(last.lexeme))
        return (1, 1, 1, 1)

    def _span(self, start_token: Token | None = None) -> tuple:
        if start_token is None:
            start_token = self.tokens[0]
        end_token = self._previous()
        return (
            start_token.line,
            start_token.col,
            end_token.line,
            end_token.col + len(end_token.lexeme),
        )

    def _synchronize(self):
        """Skip tokens until a statement boundary is found (error recovery)."""
        while not self._is_at_end():
            if self._previous().type == TokenType.SEMICOLON:
                return
            t = self._peek().type
            if t in (
                TokenType.DRINK,
                TokenType.POUR,
                TokenType.SIP,
                TokenType.THIRSTY,
                TokenType.REFILL,
                TokenType.RETURN,
                TokenType.IMPORT,
                TokenType.GLASS,
                TokenType.FOUNTAIN,
                TokenType.SPILLAGE,
                TokenType.SHIELD,
                TokenType.MUTATION,
                TokenType.REQUIRES,
                TokenType.RBRACE,
                TokenType.EOF,
            ):
                return
            self._advance()

    # === Module Header ===

    def _parse_module_header(self) -> ModuleHeader | None:
        if not self._match(TokenType.MODULE):
            return None
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected module name"
        )
        self._expect(TokenType.COLON, "E901", detail="Expected ':' after module name")
        self._peek()
        mode = "core"
        if self._match(TokenType.GOVERNED):
            mode = "governed"
        elif self._match(TokenType.CORE):
            mode = "core"
        elif self._match(TokenType.STRICT):
            mode = "strict"
        elif self._match(TokenType.PURE):
            mode = "pure"
        else:
            self.errors.append(
                make_error(
                    "E901",
                    span=self._current_span(),
                    detail="Expected mode (core/governed/strict/pure)",
                )
            )
            if self._check(TokenType.IDENTIFIER):
                self._advance()
        span = self._span(name_token)
        return ModuleHeader(name=name_token.lexeme, mode=mode, span=span)

    # === Statement Parsing ===

    def _parse_statement(self) -> object | None:
        t = self._peek().type

        if (
            t == TokenType.IDENTIFIER
            and self._peek().lexeme == "type"
            and self._peek_next().type == TokenType.IDENTIFIER
            and self._peek_next().line == self._peek().line
            and self._peek_next(2).type in (TokenType.ASSIGN, TokenType.LBRACKET)
        ):
            return self._parse_type_alias()

        if (
            self._generator_body
            and t == TokenType.IDENTIFIER
            and self._peek().lexeme == "yield"
        ):
            start = self._advance()
            value = self._parse_expr()
            self._match(TokenType.SEMICOLON)
            return YieldStmt(value=value, span=self._span(start))
        if t == TokenType.DRINK:
            return self._parse_variable_decl()
        elif t == TokenType.LET:
            return self._parse_let_decl()
        elif t == TokenType.FOR:
            return self._parse_for_stmt()
        elif t == TokenType.IDENTIFIER and self._peek_next(1).type == TokenType.COLONEQ:
            return self._parse_walrus_decl()
        elif t == TokenType.POUR:
            return self._parse_pour_stmt()
        elif t == TokenType.SIP:
            return self._parse_sip_stmt()
        elif t == TokenType.THIRSTY:
            return self._parse_if_stmt()
        elif t == TokenType.REFILL:
            return self._parse_refill_stmt()
        elif t == TokenType.TIMES:
            return self._parse_times_stmt()
        elif t == TokenType.RETURN:
            return self._parse_return_stmt()
        elif t == TokenType.IMPORT:
            return self._parse_import_stmt()
        elif t == TokenType.LBRACE:
            return self._parse_block()
        elif t == TokenType.GLASS:
            after_glass = self._peek_next().type
            if after_glass == TokenType.STAR:
                after_glass = self._peek_next(2).type
            if after_glass == TokenType.LPAREN:
                return self._parse_expr_statement()
            return self._parse_function_decl()
        elif t == TokenType.FOUNTAIN:
            return self._parse_class_decl()
        elif t == TokenType.SPILLAGE:
            return self._parse_spillage_stmt()
        elif t == TokenType.CLEANUP:
            return self._parse_cleanup_stmt()
        elif t == TokenType.THROW:
            return self._parse_throw_stmt()
        elif t == TokenType.SHIELD:
            return self._parse_security_block("shield")
        elif t == TokenType.MORPH:
            return self._parse_morph_def()
        elif t == TokenType.DETECT:
            return self._parse_security_block("detect")
        elif t == TokenType.DEFEND:
            return self._parse_defend_strat()
        elif t == TokenType.CASCADE:
            return self._parse_cascade_call()
        elif t == TokenType.ENUM:
            return self._parse_enum_decl()
        elif t == TokenType.STRUCT:
            return self._parse_struct_decl()
        elif t == TokenType.INTERFACE:
            return self._parse_interface_decl()
        elif t == TokenType.MUTATION:
            return self._parse_shadow_thirst_mutation()
        elif t == TokenType.SYMBOL:
            return self._parse_tscg_symbol()
        elif t == TokenType.PIPE:
            return self._parse_pipe_block_stmt()
        else:
            return self._parse_expr_statement()

    def _parse_pipe_block_stmt(self) -> ExprStmt:
        """Parse | [>] expression — pipe block statement.

        At statement level, pipes a value through a pipeline expression.
        The pipe symbol introduces an expression that may contain further
        infix pipe operators (| for PipeExpr).
        """
        start = self._advance()  # consume PIPE
        self._match(TokenType.GT)  # optional > for |>
        expr = self._parse_expr()
        self._expect(
            TokenType.SEMICOLON, "E901", detail="Expected ';' after pipe expression"
        )
        return ExprStmt(expr=expr, span=self._span(start))

    @_nested_syntax
    def _parse_block(
        self, *, loop_depth: int | None = None, generator: bool | None = None
    ) -> BlockStmt:
        previous = self._loop_depth
        previous_generator = self._generator_body
        if loop_depth is not None:
            self._loop_depth = loop_depth
        if generator is not None:
            self._generator_body = generator
        try:
            if generator and not self._check(TokenType.LBRACE):
                self._expect(TokenType.LBRACE)
            start = self._advance()  # consume {
            stmts = []
            while not self._check(TokenType.RBRACE) and not self._is_at_end():
                stmt = self._parse_statement()
                if stmt:
                    stmts.append(stmt)
                else:
                    self._advance()
            self._expect(TokenType.RBRACE, "E901", detail="Expected '}' to close block")
            return BlockStmt(statements=stmts, span=self._span(start))
        finally:
            self._loop_depth = previous
            self._generator_body = previous_generator

    def _parse_variable_decl(self) -> VariableDecl:
        start = self._advance()  # drink
        is_mut = self._match(TokenType.MUT)
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected variable name after 'drink'"
        )
        var_type = None
        if self._match(TokenType.COLON):
            var_type = self._parse_type_name()
        init_expr = None
        if self._match(TokenType.ASSIGN):
            init_expr = self._parse_expr()
        elif self._match(TokenType.EQ):
            init_expr = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return VariableDecl(
            name=name_token.lexeme,
            var_type=var_type,
            init_expr=init_expr,
            is_mut=is_mut,
            span=self._span(start),
        )

    def _parse_let_decl(self) -> VariableDecl:
        """let name [: type] = expr — immutable binding (analogous to `drink`)."""
        start = self._advance()  # let
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected variable name after 'let'"
        )
        var_type = None
        if self._match(TokenType.COLON):
            var_type = self._parse_type_name()
        init_expr = None
        if self._match(TokenType.ASSIGN):
            init_expr = self._parse_expr()
        elif self._match(TokenType.EQ):
            init_expr = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return VariableDecl(
            name=name_token.lexeme,
            var_type=var_type,
            init_expr=init_expr,
            is_mut=False,
            span=self._span(start),
        )

    def _parse_walrus_decl(self) -> VariableDecl:
        """name := expr — define-and-assign a new mutable binding."""
        name_token = self._advance()  # identifier
        self._advance()  # :=
        init_expr = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return VariableDecl(
            name=name_token.lexeme,
            var_type=None,
            init_expr=init_expr,
            is_mut=True,
            span=self._span(name_token),
        )

    def _parse_for_stmt(self) -> ForStmt:
        """for [(] x in iterable [)] { body } — keyword form of refill(x in xs)."""
        start = self._advance()  # for
        has_paren = self._match(TokenType.LPAREN)
        var_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected loop variable after 'for'"
        )
        self._expect(TokenType.IN, "E901", detail="Expected 'in' after loop variable")
        iterable = self._parse_expr()
        if has_paren:
            self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after iterable")
        body = self._parse_block(loop_depth=self._loop_depth + 1)
        return ForStmt(
            variable=Identifier(name=var_token.lexeme, span=self._span(var_token)),
            iterable=iterable,
            body=body,
            span=self._span(start),
        )

    def _parse_pour_stmt(self) -> PourStmt:
        start = self._advance()
        value = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return PourStmt(value=value, span=self._span(start))

    def _parse_sip_stmt(self) -> SipStmt:
        start = self._advance()
        target = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return SipStmt(target=target, span=self._span(start))

    @_nested_syntax
    def _parse_if_stmt(self) -> IfStmt:
        start = self._advance()  # thirsty
        self._expect(TokenType.LPAREN, "E901", detail="Expected '(' after 'thirsty'")
        condition = self._parse_expr()
        self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after condition")
        then_block = self._parse_block()
        else_block: Stmt | None = None
        if self._match(TokenType.HYDRATED):
            if self._check(TokenType.THIRSTY):
                else_block = self._parse_if_stmt()  # else if
            else:
                else_block = self._parse_block()
        return IfStmt(
            condition=condition,
            then_block=then_block,
            else_block=else_block,
            span=self._span(start),
        )

    def _parse_refill_stmt(self) -> WhileStmt | ForStmt | CStyleForStmt:
        start = self._advance()  # refill
        self._expect(TokenType.LPAREN, "E901", detail="Expected '(' after 'refill'")
        # for-each loop: refill(var in iterable)
        if (
            self._check(TokenType.IDENTIFIER)
            and self._peek_next(1).type == TokenType.IN
        ):
            var_token = self._advance()
            self._advance()  # in
            iterable = self._parse_expr()
            self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after iterable")
            body = self._parse_block(loop_depth=self._loop_depth + 1)
            return ForStmt(
                variable=Identifier(name=var_token.lexeme, span=self._span(var_token)),
                iterable=iterable,
                body=body,
                span=self._span(start),
            )
        # C-style for: refill(init; cond; step). A declaration initializer
        # (drink/let) unambiguously marks this form; an expression initializer
        # is distinguished from a plain while condition by the trailing ';'.
        if self._check(TokenType.DRINK):
            init = self._parse_variable_decl()  # consumes its own optional ';'
            return self._finish_cstyle_for(start, init)
        if self._check(TokenType.LET):
            init = self._parse_let_decl()
            return self._finish_cstyle_for(start, init)
        first = self._parse_expr()
        if self._match(TokenType.SEMICOLON):
            expr_init = (
                first
                if isinstance(first, AssignStmt)
                else ExprStmt(expr=first, span=first.span)
            )
            return self._finish_cstyle_for(start, expr_init)
        # While loop: refill(condition)
        self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after condition")
        body = self._parse_block(loop_depth=self._loop_depth + 1)
        return WhileStmt(condition=first, body=body, span=self._span(start))

    def _finish_cstyle_for(self, start, init) -> CStyleForStmt:
        """Keep the loop update separate from the body and its cleanup."""
        # The loop counter is reassigned by the step clause, so a declaration
        # initializer is implicitly mutable (no `mut` keyword required).
        if isinstance(init, VariableDecl):
            init.is_mut = True
        condition = self._parse_expr()
        self._expect(
            TokenType.SEMICOLON, "E901", detail="Expected ';' after loop condition"
        )
        step_expr = self._parse_expr()
        step = (
            step_expr
            if isinstance(step_expr, AssignStmt)
            else ExprStmt(expr=step_expr, span=step_expr.span)
        )
        self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after loop step")
        body = self._parse_block(loop_depth=self._loop_depth + 1)
        return CStyleForStmt(
            initializer=init,
            condition=condition,
            update=step,
            body=body,
            span=self._span(start),
        )

    def _parse_times_stmt(self) -> TimesStmt:
        start = self._advance()  # times
        count = self._parse_expr()
        body = self._parse_block(loop_depth=self._loop_depth + 1)
        return TimesStmt(count=count, body=body, span=self._span(start))

    def _parse_return_stmt(self) -> ReturnStmt:
        start = self._advance()
        value = None
        if not self._check(TokenType.SEMICOLON) and not self._check(TokenType.RBRACE):
            value = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return ReturnStmt(value=value, span=self._span(start))

    def _parse_import_stmt(self) -> ImportStmt:
        start = self._advance()
        path_token = self._expect(
            TokenType.STRING,
            "E901",
            detail="Expected module path string after 'import'",
        )
        alias = None
        if self._match(TokenType.AS):
            alias_token = self._expect(
                TokenType.IDENTIFIER, "E901", detail="Expected alias name after 'as'"
            )
            alias = alias_token.lexeme
        self._match(TokenType.SEMICOLON)
        return ImportStmt(
            module_path=path_token.lexeme, alias=alias, span=self._span(start)
        )

    def _parse_effects(self) -> tuple[Effect, ...] | None:
        """Parse the contextual clause between a function signature and body."""
        if not self._check(TokenType.IDENTIFIER) or self._peek().lexeme != "effects":
            return None
        start = self._advance()
        self._expect(TokenType.LBRACKET, detail="Expected '[' after effects")
        entries: list[Effect] = []
        if not self._check(TokenType.RBRACKET):
            while True:
                if len(entries) >= MAX_EFFECTS:
                    raise ValueError(
                        f"An effects clause accepts at most {MAX_EFFECTS} entries"
                    )
                action = (
                    self._advance()
                    if self._check(TokenType.IMPORT)
                    else self._expect(
                        TokenType.IDENTIFIER, detail="Expected effect action"
                    )
                )
                target = self._expect(
                    TokenType.STRING, detail="Expected quoted effect target"
                )
                entries.append((action.lexeme, target.lexeme))
                if not self._match(TokenType.COMMA):
                    break
        self._expect(TokenType.RBRACKET, detail="Expected ']' after effects clause")
        try:
            checked_effects(entries)
        except ValueError as error:
            self.errors.append(
                make_error("E901", span=self._span(start), detail=str(error))
            )
        return tuple(entries)

    def _parse_function_decl(self) -> FunctionDecl | GovernedFunctionDecl:
        start = self._advance()  # glass
        generator = self._match(TokenType.STAR)
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected function name after 'glass'"
        )
        params, defaults = self._parse_params(allow_defaults=True)
        return_type = None
        if self._match(TokenType.ARROW):
            return_type = self._parse_type_name()
        effects = self._parse_effects()
        # Governance clauses (any order): requires / ensures / invariant.
        clauses = {}
        while self._check(TokenType.REQUIRES, TokenType.ENSURES, TokenType.INVARIANT):
            kind = self._advance().type
            c_start = self.current
            expr = self._parse_expr()
            text = self._annotation_text(c_start, self.current)
            clauses[kind] = (expr, text)
        body = self._parse_block(loop_depth=0, generator=generator)
        if clauses:
            if generator:
                self.errors.append(
                    make_error(
                        "E901",
                        span=self._span(start),
                        detail="Generator declarations support effects clauses only",
                    )
                )
            req = clauses.get(TokenType.REQUIRES, (None, None))
            ens = clauses.get(TokenType.ENSURES, (None, None))
            inv = clauses.get(TokenType.INVARIANT, (None, None))
            return GovernedFunctionDecl(
                name=name_token.lexeme,
                params=params,
                return_type=return_type,
                body=body,
                requires_annotation=req[1],
                requires_expr=req[0],
                ensures_annotation=ens[1],
                ensures_expr=ens[0],
                invariant_annotation=inv[1],
                invariant_expr=inv[0],
                effects=effects,
                defaults=defaults,
                span=self._span(start),
            )
        declaration = GeneratorDecl if generator else FunctionDecl
        return declaration(
            name=name_token.lexeme,
            params=params,
            return_type=return_type,
            body=body,
            effects=effects,
            defaults=defaults,
            span=self._span(start),
        )

    def _annotation_text(self, start: int, end: int) -> str:
        parts = []
        for token in self.tokens[start:end]:
            if token.type == TokenType.STRING:
                parts.append(json.dumps(token.lexeme))
            else:
                parts.append(token.lexeme)
        return " ".join(parts)

    def _parse_class_decl(self) -> ClassDecl:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected class name after 'fountain'"
        )
        declaration = ClassDecl
        if self._check(TokenType.IDENTIFIER) and self._peek().lexeme == "implements":
            self._advance()
            protocol = self._expect(
                TokenType.IDENTIFIER,
                "E901",
                detail="Expected Iterable after 'implements'",
            )
            if protocol.lexeme != "Iterable":
                self.errors.append(
                    make_error(
                        "E901",
                        span=self._span(start),
                        detail="Unsupported fountain protocol; expected Iterable",
                    )
                )
            declaration = IterableFountainDecl
        self._expect(TokenType.LBRACE, "E901", detail="Expected '{' for class body")
        fields = []
        methods = []
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            if self._check(TokenType.GLASS):
                method = self._parse_function_decl()
                if isinstance(method, GeneratorDecl) and method.name == "init":
                    self.errors.append(
                        make_error(
                            "E901",
                            span=method.span,
                            detail="A fountain initializer cannot be a generator",
                        )
                    )
                methods.append(method)
            elif self._check(TokenType.DRINK) or self._check(TokenType.IDENTIFIER):
                # field: [drink [mut]] name [: type] [= default]
                self._match(TokenType.DRINK)
                self._match(TokenType.MUT)
                name_t = self._expect(
                    TokenType.IDENTIFIER, "E901", detail="Expected field name"
                )
                var_type = None
                if self._match(TokenType.COLON):
                    var_type = self._parse_type_name()
                default_expr = None
                if self._match(TokenType.ASSIGN):
                    default_expr = self._parse_expr()
                fields.append((name_t.lexeme, var_type, default_expr))
                self._match(TokenType.SEMICOLON)
            else:
                self._advance()
        self._expect(TokenType.RBRACE, "E901", detail="Expected '}' to close class")
        return declaration(
            name=name_token.lexeme,
            methods=methods,
            fields=fields,
            span=self._span(start),
        )

    def _parse_type_alias(self) -> TypeAliasDecl:
        start = self._advance()
        name = self._expect(TokenType.IDENTIFIER).lexeme
        parameters: list[str] = []
        if self._match(TokenType.LBRACKET):
            parameters.append(self._expect(TokenType.IDENTIFIER).lexeme)
            while self._match(TokenType.COMMA):
                parameters.append(self._expect(TokenType.IDENTIFIER).lexeme)
            self._expect(TokenType.RBRACKET)
        self._expect(TokenType.ASSIGN)
        target = self._parse_type_name()
        self._match(TokenType.SEMICOLON)
        return TypeAliasDecl(
            name=name,
            parameters=tuple(parameters),
            target=target,
            span=self._span(start),
        )

    @_nested_syntax
    def _parse_type_name(self) -> str:
        token = self._expect(TokenType.IDENTIFIER, "E901", detail="Expected type name")
        name = token.lexeme
        if self._match(TokenType.LBRACKET):
            arguments = [self._parse_type_name()]
            while self._match(TokenType.COMMA):
                arguments.append(self._parse_type_name())
            self._expect(
                TokenType.RBRACKET, "E901", detail="Expected ']' after type arguments"
            )
            name += "[" + ", ".join(arguments) + "]"
        return name

    def _parse_params(self, *, allow_defaults=False) -> tuple[list, tuple[Expr, ...]]:
        params = []
        defaults: list[Expr] = []
        start = self._expect(
            TokenType.LPAREN, "E901", detail="Expected '(' for parameters"
        )
        if not self._check(TokenType.RPAREN):
            while True:
                name = self._expect(
                    TokenType.IDENTIFIER, "E901", detail="Expected parameter name"
                )
                annotation = (
                    self._parse_type_name() if self._match(TokenType.COLON) else None
                )
                params.append((name.lexeme, annotation))
                if self._match(TokenType.ASSIGN):
                    defaults.append(self._parse_expr())
                    if not allow_defaults:
                        self.errors.append(
                            make_error(
                                "E901",
                                span=self._span(name),
                                detail="Defaults require a function body",
                            )
                        )
                elif defaults:
                    self.errors.append(
                        make_error(
                            "E901",
                            span=self._span(name),
                            detail="Required parameter follows a parameter with a default",
                        )
                    )
                if not self._match(TokenType.COMMA):
                    break
        self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after parameters")
        result = tuple(defaults)
        try:
            validate_defaults(result, len(params))
        except ValueError as error:
            self.errors.append(
                make_error("E901", span=self._span(start), detail=str(error))
            )
        return params, result

    def _parse_spillage_stmt(self) -> SpillageStmt:
        start = self._advance()
        body = self._parse_block()
        handlers = []
        while self._match(TokenType.ERROR):
            # error [(name)] { handler_block } — the optional binding name
            # receives the thrown value inside the handler block.
            error_var = None
            if self._match(TokenType.LPAREN):
                name_token = self._expect(
                    TokenType.IDENTIFIER,
                    "E901",
                    detail="Expected error binding name after '('",
                )
                error_var = name_token.lexeme
                self._expect(
                    TokenType.RPAREN, "E901", detail="Expected ')' after error binding"
                )
            handler_block = self._parse_block()
            handlers.append((error_var, handler_block))
        return SpillageStmt(body=body, handlers=handlers, span=self._span(start))

    def _parse_cleanup_stmt(self) -> CleanupStmt:
        start = self._advance()
        body = self._parse_block()
        self._expect(
            TokenType.FINALLY, "E901", detail="Expected 'finally' after cleanup body"
        )
        finalizer = self._parse_block()
        return CleanupStmt(body=body, finalizer=finalizer, span=self._span(start))

    def _parse_throw_stmt(self) -> ThrowStmt:
        start = self._advance()
        value = self._parse_expr()
        self._match(TokenType.SEMICOLON)
        return ThrowStmt(value=value, span=self._span(start))

    def _parse_security_block(self, block_type: str) -> SecurityBlock:
        start = self._advance()
        body = self._parse_block()
        return SecurityBlock(block_type=block_type, body=body, span=self._span(start))

    def _parse_sanitize_expr(self) -> SanitizeExpr:
        start = self._advance()
        expr = self._parse_expr()
        return SanitizeExpr(expr=expr, span=self._span(start))

    def _parse_armor_expr(self) -> ArmorExpr:
        start = self._advance()
        expr = self._parse_expr()
        return ArmorExpr(expr=expr, span=self._span(start))

    def _parse_morph_def(self) -> MorphDef:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected morph name"
        )
        params, defaults = self._parse_params(allow_defaults=True)
        body = self._parse_block(loop_depth=0, generator=False)
        return MorphDef(
            name=name_token.lexeme,
            params=params,
            body=body,
            defaults=defaults,
            span=self._span(start),
        )

    def _parse_defend_strat(self) -> DefendStrat:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected defend strategy name"
        )
        # Parse policy name
        policy = ""
        if self._match(TokenType.LPAREN):
            policy_token = self._expect(
                TokenType.IDENTIFIER, "E901", detail="Expected policy name"
            )
            policy = policy_token.lexeme
            self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after policy")
        # Parse actions block
        self._expect(TokenType.LBRACE, "E901", detail="Expected '{' for actions")
        actions = []
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            actions.append(self._parse_expr())
            self._match(TokenType.SEMICOLON)
        self._expect(TokenType.RBRACE, "E901", detail="Expected '}' after actions")
        return DefendStrat(
            name=name_token.lexeme,
            policy=policy,
            actions=actions,
            span=self._span(start),
        )

    def _parse_enum_decl(self) -> EnumDecl:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected enum name"
        )
        self._expect(TokenType.LBRACE, "E901", detail="Expected '{' for enum variants")
        variants = []
        payloads = {}
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            var_token = self._expect(TokenType.IDENTIFIER)
            variants.append(var_token.lexeme)
            if self._check(TokenType.LPAREN):
                params, _ = self._parse_params()
                if params:
                    payloads[var_token.lexeme] = params
                else:
                    self.errors.append(
                        make_error(
                            "E901",
                            span=self._span(var_token),
                            detail="A payload variant requires at least one field",
                        )
                    )
            if not self._match(TokenType.COMMA):
                break
            if self._check(TokenType.RBRACE):
                self._expect(TokenType.IDENTIFIER)
        self._expect(TokenType.RBRACE)
        return EnumDecl(
            name=name_token.lexeme,
            variants=variants,
            payloads=payloads,
            span=self._span(start),
        )

    def _parse_struct_decl(self) -> StructDecl:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected struct name"
        )
        self._expect(TokenType.LBRACE, "E901", detail="Expected '{' for struct fields")
        fields = []
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            position = self.current
            field_token = self._expect(
                TokenType.IDENTIFIER, "E901", detail="Expected field name"
            )
            field_type = None
            if self._match(TokenType.COLON):
                field_type = self._parse_type_name()
            fields.append((field_token.lexeme, field_type))
            self._match(TokenType.SEMICOLON)
            if self.current == position:
                # _expect diagnoses without consuming. Invalid separators or
                # field names must still make progress during recovery.
                self._advance()
        self._expect(
            TokenType.RBRACE, "E901", detail="Expected '}' after struct fields"
        )
        return StructDecl(name=name_token.lexeme, fields=fields, span=self._span(start))

    def _parse_interface_decl(self) -> InterfaceDecl:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected interface name"
        )
        self._expect(
            TokenType.LBRACE, "E901", detail="Expected '{' for interface methods"
        )
        methods = []
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            position = self.current
            method_token = self._expect(
                TokenType.IDENTIFIER, "E901", detail="Expected method name"
            )
            params, _ = self._parse_params()
            ret_type = None
            if self._match(TokenType.ARROW):
                ret_type = self._parse_type_name()
            methods.append((method_token.lexeme, params, ret_type))
            self._match(TokenType.SEMICOLON)
            if self.current == position:
                self._advance()
        self._expect(
            TokenType.RBRACE, "E901", detail="Expected '}' after interface methods"
        )
        return InterfaceDecl(
            name=name_token.lexeme, methods=methods, span=self._span(start)
        )

    def _parse_cascade_call(self) -> CascadeCall:
        start = self._advance()
        expr = self._parse_expr()
        return CascadeCall(expr=expr, span=self._span(start))

    def _parse_new_expr(self) -> NewExpr:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected class name after 'new'"
        )
        args, names = (
            self._parse_call_arguments() if self._match(TokenType.LPAREN) else ([], ())
        )
        return NewExpr(
            class_name=name_token.lexeme,
            args=args,
            arg_names=names,
            span=self._span(start),
        )

    def _parse_shadow_thirst_mutation(self) -> ShadowThirstMutation:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected mutation name"
        )
        self._expect(TokenType.LBRACE, "E901", detail="Expected '{' for mutation body")
        self._expect(
            TokenType.VALIDATED_CANONICAL,
            "E901",
            detail="Expected 'validated_canonical'",
        )
        self._expect(
            TokenType.LBRACE, "E901", detail="Expected '{' for validated_canonical"
        )
        shadow_block = None
        invariant_block = None
        canonical_block = None
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            if self._match(TokenType.SHADOW):
                shadow_block = self._parse_block()
            elif self._match(TokenType.INVARIANT):
                invariant_block = self._parse_block()
            elif self._match(TokenType.CANONICAL):
                canonical_block = self._parse_block()
            else:
                self._advance()
        self._expect(
            TokenType.RBRACE, "E901", detail="Expected '}' after validated_canonical"
        )
        self._expect(
            TokenType.RBRACE, "E901", detail="Expected '}' after mutation body"
        )
        return ShadowThirstMutation(
            name=name_token.lexeme,
            shadow_block=shadow_block,
            invariant_block=invariant_block,
            canonical_block=canonical_block,
            span=self._span(start),
        )

    def _parse_tscg_symbol(self) -> object:
        start = self._advance()
        name_token = self._expect(
            TokenType.IDENTIFIER, "E901", detail="Expected TSCG symbol name"
        )
        self._match(TokenType.SEMICOLON)
        return SymbolStmt(symbol_name=name_token.lexeme, span=self._span(start))

    def _parse_expr_statement(self) -> Stmt:
        start = self._peek()
        expr = self._parse_expr()
        if (
            start.type == TokenType.IDENTIFIER
            and start.lexeme == "match"
            and isinstance(expr, CallExpr)
            and isinstance(expr.callee, Identifier)
            and expr.callee.name == "match"
            and self._match(TokenType.AS)
        ):
            return self._parse_enum_match(start, expr)
        self._match(TokenType.SEMICOLON)
        # `x = y` parses as an AssignStmt; return it directly so it dispatches
        # to _execute_assign. Wrapping it in an ExprStmt would route it through
        # expression evaluation, which has no AssignStmt branch — making the
        # assignment a silent no-op.
        if isinstance(expr, AssignStmt):
            return expr
        if (
            start.type == TokenType.IDENTIFIER
            and isinstance(expr, Identifier)
            and (operation := expr.name) in ("break", "continue")
        ):
            if self._loop_depth:
                return LoopControlStmt(
                    operation="break" if operation == "break" else "continue",
                    span=expr.span,
                )
            self.errors.append(
                make_error(
                    "E901",
                    span=expr.span,
                    detail=f"'{operation}' requires an enclosing loop",
                )
            )
        return ExprStmt(expr=expr, span=self._span(start))

    def _parse_enum_match(self, start: Token, call: CallExpr) -> MatchStmt:
        if len(call.args) != 1 or call.arg_names:
            self.errors.append(
                make_error(
                    "E901",
                    span=call.span,
                    detail="match requires one positional subject",
                )
            )
        subject = (
            call.args[0] if call.args else Identifier(name="__error__", span=call.span)
        )
        identifier = self._expect(TokenType.IDENTIFIER)
        constructor: Expr = Identifier(
            name=identifier.lexeme, span=self._span(identifier)
        )
        while self._match(TokenType.DOT):
            member = self._expect(TokenType.IDENTIFIER)
            constructor = MemberAccess(
                obj=constructor, member=member.lexeme, span=self._span(identifier)
            )
        self._expect(TokenType.LBRACE)
        cases = []
        bindings = {}
        while self._check(TokenType.IDENTIFIER) and self._peek().lexeme == "case":
            self._advance()
            label = self._expect(TokenType.IDENTIFIER)
            if self._match(TokenType.LPAREN):
                names = []
                if not self._check(TokenType.RPAREN):
                    names.append(self._expect(TokenType.IDENTIFIER).lexeme)
                    while self._match(TokenType.COMMA):
                        names.append(self._expect(TokenType.IDENTIFIER).lexeme)
                self._expect(TokenType.RPAREN)
                bindings[label.lexeme] = tuple(names)
            if not self._check(TokenType.LBRACE):
                self._expect(TokenType.LBRACE)
                break
            cases.append((label.lexeme, self._parse_block()))
        if not cases:
            self.errors.append(
                make_error(
                    "E901",
                    span=self._current_span(),
                    detail="match requires at least one case",
                )
            )
        self._expect(TokenType.RBRACE)
        self._match(TokenType.SEMICOLON)
        return MatchStmt(
            subject=subject,
            constructor=constructor,
            cases=cases,
            bindings=bindings,
            span=self._span(start),
        )

    # === Expression Parsing with Precedence ===

    @_nested_syntax
    def _parse_expr(self, precedence: int = 0) -> Expr:
        """Parse expression with Pratt-style precedence climbing."""
        prefix = self._parse_prefix()
        if prefix is None:
            t = self._peek()
            lexeme = t.lexeme if len(t.lexeme) <= 80 else t.lexeme[:80] + "..."
            msg = f"Unexpected token: {t.type.name} ('{lexeme}')"
            # Check "did you mean?" for identifiers
            if t.type == TokenType.IDENTIFIER:
                suggestions = _nearest_match(t.lexeme, list(KEYWORDS.keys()))
                if suggestions:
                    msg += f" Did you mean: {', '.join(suggestions)}?"
            self.errors.append(
                make_error("E901", span=self._current_span(), detail=msg)
            )
            self._advance()
            return Identifier(name="__error__", span=self._current_span())

        while precedence < self._get_precedence(prefix):
            token = self._peek()
            op = token.type
            # Capture the operator's precedence BEFORE advancing past it. After
            # _advance() the current token is the right operand (precedence 0 for
            # literals/identifiers), so reading precedence post-advance silently
            # collapsed every operator to one right-associative level.
            op_prec = self._get_precedence(prefix)
            # The loop guard above is strict (`precedence < peek`), so a left-
            # associative operator recurses at `op_prec` (the right side grabs
            # only strictly-tighter operators; an equal-precedence operator
            # returns here and binds to the new left). A right-associative
            # operator recurses at `op_prec - 1` so it also grabs its equal.
            if op == TokenType.ASSIGN or op == TokenType.EQ:
                self._advance()
                right = self._parse_expr(op_prec - 1)  # right-associative
                if isinstance(prefix, SliceExpr):
                    self.errors.append(
                        make_error(
                            "E901",
                            span=prefix.span,
                            detail="Slice assignment is not supported",
                        )
                    )
                # Assignment is parsed at expression precedence but yields a
                # statement node (AssignStmt); the caller handles it as such.
                return AssignStmt(  # type: ignore[return-value]
                    target=prefix,
                    value=right,
                    span=(prefix.span[0], prefix.span[1], right.span[2], right.span[3]),
                )
            elif op == TokenType.IDENTIFIER and token.lexeme == "is":
                self._advance()
                annotation = self._parse_type_name()
                end = self._span(self._previous())
                prefix = TypeTest(
                    value=prefix,
                    annotation=annotation,
                    span=(prefix.span[0], prefix.span[1], end[2], end[3]),
                )
            elif op == TokenType.LPAREN:
                prefix = self._parse_call_suffix(prefix)
            elif op == TokenType.LBRACKET:
                prefix = self._parse_subscript_suffix(prefix)
            elif op == TokenType.PIPE:
                self._advance()
                right = self._parse_expr(op_prec)
                prefix = PipeExpr(
                    left=prefix,
                    right=right,
                    span=(prefix.span[0], prefix.span[1], right.span[2], right.span[3]),
                )
            elif op in (
                TokenType.PLUS,
                TokenType.MINUS,
                TokenType.STAR,
                TokenType.SLASH,
                TokenType.PERCENT,
                TokenType.EQEQ,
                TokenType.NE,
                TokenType.LT,
                TokenType.GT,
                TokenType.LE,
                TokenType.GE,
                TokenType.AND,
                TokenType.OR,
            ):
                self._advance()
                right = self._parse_expr(op_prec)  # left-associative
                prefix = BinaryOp(
                    left=prefix,
                    op=op,
                    right=right,
                    span=(prefix.span[0], prefix.span[1], right.span[2], right.span[3]),
                )
            elif op == TokenType.PIPEPIPE:
                self._advance()
                right = self._parse_expr(op_prec)
                prefix = CombineExpr(
                    left=prefix,
                    op="||",
                    right=right,
                    span=(prefix.span[0], prefix.span[1], right.span[2], right.span[3]),
                )
            elif op == TokenType.HATHAT:
                self._advance()
                right = self._parse_expr(op_prec)
                prefix = CombineExpr(
                    left=prefix,
                    op="^",
                    right=right,
                    span=(prefix.span[0], prefix.span[1], right.span[2], right.span[3]),
                )
            elif op == TokenType.ARROW:
                self._advance()
                right = self._parse_expr(op_prec)
                prefix = PipelineExpr(
                    left=prefix,
                    right=right,
                    span=(prefix.span[0], prefix.span[1], right.span[2], right.span[3]),
                )
            elif op == TokenType.DOT:
                self._advance()
                # After '.', the word is a member name in the object's
                # namespace, not a language keyword: accept any token whose
                # lexeme is a valid identifier (e.g. `log.error`, where `error`
                # otherwise lexes as the ERROR keyword).
                if (
                    not self._check(TokenType.IDENTIFIER)
                    and self._peek().lexeme.isidentifier()
                ):
                    member_token = self._advance()
                else:
                    member_token = self._expect(
                        TokenType.IDENTIFIER,
                        "E901",
                        detail="Expected method/property name after '.'",
                    )
                member = MemberAccess(
                    obj=prefix,
                    member=member_token.lexeme,
                    span=(
                        prefix.span[0],
                        prefix.span[1],
                        member_token.line,
                        member_token.col + len(member_token.lexeme),
                    ),
                )
                prefix = (
                    self._parse_call_suffix(member)
                    if self._check(TokenType.LPAREN)
                    else member
                )
            else:
                break
        return prefix

    def _parse_prefix(self) -> Expr | None:
        """Parse prefix expressions (literals, identifiers, unary operators)."""
        t = self._peek().type

        if t == TokenType.INT:
            return self._parse_int_literal()
        elif t == TokenType.FLOAT:
            return self._parse_float_literal()
        elif t == TokenType.STRING:
            return self._parse_string_literal()
        elif t == TokenType.BOOL_TRUE:
            return self._parse_bool_literal(True)
        elif t == TokenType.BOOL_FALSE:
            return self._parse_bool_literal(False)
        elif t == TokenType.NONE:
            return self._parse_none_literal()
        elif t == TokenType.IDENTIFIER:
            id_token = self._advance()
            if (
                id_token.lexeme == "result"
                and self._check(TokenType.IDENTIFIER)
                and self._peek().line == id_token.line
            ):
                variant = self._peek().lexeme
                if variant in ("ok", "err"):
                    self._advance()
                    self._expect(
                        TokenType.LPAREN, detail="Expected '(' after Result variant"
                    )
                    value = self._parse_expr()
                    self._expect(
                        TokenType.RPAREN, detail="Expected ')' after Result payload"
                    )
                    return ResultLiteral(
                        is_ok=variant == "ok", value=value, span=self._span(id_token)
                    )
            return Identifier(name=id_token.lexeme, span=self._span(id_token))
        elif t == TokenType.LPAREN:
            self._advance()
            expr = self._parse_expr()
            self._expect(
                TokenType.RPAREN, "E901", detail="Expected ')' after expression"
            )
            return expr
        elif t == TokenType.LBRACKET:
            return self._parse_reservoir_literal()
        elif t == TokenType.LBRACE:
            return self._parse_dictionary_literal()
        elif t == TokenType.MINUS:
            start = self._advance()
            # Unary binds tighter than every binary operator: parse only the
            # primary (with member/call suffixes), not a trailing binary chain,
            # so -2 + 3 is (-2) + 3, not -(2 + 3).
            operand = self._parse_expr(self.UNARY_PRECEDENCE)
            return UnaryOp(operand=operand, op=TokenType.MINUS, span=self._span(start))
        elif t == TokenType.NOT:
            start = self._advance()
            # Logical `not` binds looser than comparison but tighter than
            # `and`/`or`: not a == b is not (a == b); not a and b is
            # (not a) and b. Operand grabs everything above the `and` level.
            operand = self._parse_expr(self.NOT_PRECEDENCE)
            return UnaryOp(operand=operand, op=TokenType.NOT, span=self._span(start))
        elif t == TokenType.FLOOD:
            self._advance()
            target = self._parse_expr()
            return FloodExpr(target=target, span=self._span())
        elif t == TokenType.DRIP:
            self._advance()
            target = self._parse_expr()
            return DripExpr(target=target, span=self._span())
        elif t == TokenType.CONDENSE:
            self._advance()
            target = self._parse_expr()
            return CondenseExpr(target=target, span=self._span())
        elif t == TokenType.EVAPORATE:
            self._advance()
            target = self._parse_expr()
            return EvaporateExpr(target=target, span=self._span())
        elif t == TokenType.THIS:
            # `this` is the current fountain instance. Model it as an identifier
            # named "this"; member access/assignment and method calls are then
            # handled by the existing DOT/ASSIGN infix machinery, and the
            # interpreter binds "this" in each method's call scope.
            this_token = self._advance()
            return Identifier(name="this", span=self._span(this_token))
        elif t == TokenType.THIRST:
            return self._parse_guard_expr()
        elif t == TokenType.QUENCHED:
            return self._parse_quenched_literal()
        elif t == TokenType.SANITIZE:
            return self._parse_sanitize_expr()
        elif t == TokenType.ARMOR:
            return self._parse_armor_expr()
        elif t == TokenType.NEW:
            return self._parse_new_expr()
        elif t == TokenType.CASCADE:
            return self._parse_cascade_call()
        elif t == TokenType.GLASS:
            return self._parse_lambda_expr()
        return None

    def _parse_lambda_expr(self) -> LambdaExpr:
        """Parse a plain or suspended anonymous function expression."""
        start = self._advance()  # glass
        generator = self._match(TokenType.STAR)
        params, defaults = self._parse_params(allow_defaults=True)
        return_type = None
        if self._match(TokenType.ARROW):
            return_type = self._parse_type_name()
        if generator:
            effects = self._parse_effects()
            body = self._parse_block(loop_depth=0, generator=True)
            return GeneratorExpr(
                params=params,
                body=body,
                return_type=return_type,
                defaults=defaults,
                effects=effects,
                span=self._span(start),
            )
        body = self._parse_block(loop_depth=0, generator=False)
        return LambdaExpr(
            params=params,
            body=body,
            return_type=return_type,
            defaults=defaults,
            span=self._span(start),
        )

    def _parse_int_literal(self) -> IntLiteral:
        t = self._advance()
        value = (
            int(t.lexeme, 0)
            if t.lexeme.startswith(("0x", "0X", "0b", "0B", "0o", "0O"))
            else int(t.lexeme)
        )
        return IntLiteral(value=value, span=self._span(t))

    def _parse_float_literal(self) -> FloatLiteral:
        t = self._advance()
        return FloatLiteral(value=float(t.lexeme), span=self._span(t))

    def _parse_string_literal(self) -> StringLiteral:
        t = self._advance()
        return StringLiteral(value=t.lexeme, span=self._span(t))

    def _parse_bool_literal(self, value: bool) -> BoolLiteral:
        t = self._advance()
        return BoolLiteral(value=value, span=self._span(t))

    def _parse_none_literal(self) -> NoneLiteral:
        t = self._advance()
        return NoneLiteral(span=self._span(t))

    def _parse_quenched_literal(self) -> QuenchedLiteral:
        t = self._advance()
        type_param = "Any"
        value = None
        if self._match(TokenType.LPAREN):
            if not self._check(TokenType.RPAREN):
                value = self._parse_expr()
            self._expect(
                TokenType.RPAREN, "E901", detail="Expected ')' after quenched value"
            )
        return QuenchedLiteral(type_param=type_param, value=value, span=self._span(t))

    def _parse_reservoir_literal(self) -> Expr:
        """Parse a reservoir literal or a reservoir comprehension."""
        start = self._advance()
        elements = []
        if not self._check(TokenType.RBRACKET):
            first = self._parse_expr()
            if self._match(TokenType.FOR):
                first_clause, *following = self._parse_comprehension_clauses()
                self._expect(
                    TokenType.RBRACKET,
                    "E901",
                    detail="Expected ']' after comprehension",
                )
                return ReservoirComprehension(
                    projection=first,
                    variable=first_clause.variable,
                    iterable=first_clause.iterable,
                    condition=first_clause.condition,
                    following=tuple(following),
                    span=self._span(start),
                )
            elements.append(first)
            while self._match(TokenType.COMMA):
                elements.append(self._parse_expr())
        self._expect(
            TokenType.RBRACKET, "E901", detail="Expected ']' after reservoir literal"
        )
        return ArrayLiteral(elements=elements, span=self._span(start))

    def _parse_comprehension_clauses(self) -> list[ComprehensionClause]:
        clauses: list[ComprehensionClause] = []
        while True:
            if len(clauses) >= MAX_SYNTAX_DEPTH:
                raise SourceLimitError(
                    f"comprehension exceeds {MAX_SYNTAX_DEPTH} for clauses"
                )
            variable = self._expect(
                TokenType.IDENTIFIER,
                "E901",
                detail="Expected comprehension variable after 'for'",
            )
            self._expect(
                TokenType.IN,
                "E901",
                detail="Expected 'in' after comprehension variable",
            )
            iterable = self._parse_expr()
            condition = self._parse_expr() if self._match(TokenType.THIRSTY) else None
            clauses.append(ComprehensionClause(variable.lexeme, iterable, condition))
            if not self._match(TokenType.FOR):
                return clauses

    def _parse_dictionary_literal(self) -> Expr:
        """Parse a dictionary or an ordered set comprehension."""
        start = self._advance()
        entries: list[tuple[Expr, Expr]] = []
        while not self._check(TokenType.RBRACE) and not self._is_at_end():
            key = self._parse_expr()
            if not entries and self._match(TokenType.FOR):
                first_clause, *following = self._parse_comprehension_clauses()
                self._expect(
                    TokenType.RBRACE,
                    "E901",
                    detail="Expected '}' after set comprehension",
                )
                return SetComprehension(
                    projection=key,
                    variable=first_clause.variable,
                    iterable=first_clause.iterable,
                    condition=first_clause.condition,
                    following=tuple(following),
                    span=self._span(start),
                )
            self._expect(
                TokenType.COLON, "E901", detail="Expected ':' after dictionary key"
            )
            value = self._parse_expr()
            if not entries and self._match(TokenType.FOR):
                first_clause, *following = self._parse_comprehension_clauses()
                self._expect(
                    TokenType.RBRACE, "E901", detail="Expected '}' after comprehension"
                )
                return DictComprehension(
                    key=key,
                    value=value,
                    variable=first_clause.variable,
                    iterable=first_clause.iterable,
                    condition=first_clause.condition,
                    following=tuple(following),
                    span=self._span(start),
                )
            entries.append((key, value))
            if not self._match(TokenType.COMMA):
                break
        self._expect(
            TokenType.RBRACE, "E901", detail="Expected '}' after dictionary entries"
        )
        return DictLiteral(span=self._span(start), items=entries)

    def _parse_subscript_suffix(self, obj: Expr) -> Expr:
        self._advance()  # consume [
        start = None if self._check(TokenType.COLON) else self._parse_expr()
        if self._match(TokenType.COLON):
            stop = (
                None
                if self._check(TokenType.COLON) or self._check(TokenType.RBRACKET)
                else self._parse_expr()
            )
            step = None
            if self._match(TokenType.COLON) and not self._check(TokenType.RBRACKET):
                step = self._parse_expr()
            close = self._expect(TokenType.RBRACKET, "E901")
            return SliceExpr(
                obj=obj,
                start=start,
                stop=stop,
                step=step,
                span=(obj.span[0], obj.span[1], close.line, close.col + 1),
            )
        close = self._expect(TokenType.RBRACKET, "E901")
        assert start is not None
        return Subscript(
            obj=obj,
            index=start,
            span=(obj.span[0], obj.span[1], close.line, close.col + 1),
        )

    def _parse_call_arguments(self) -> tuple[list[Expr], tuple[str, ...]]:
        args = []
        names: list[str] = []
        seen: set[str] = set()
        if not self._check(TokenType.RPAREN):
            while True:
                if (
                    self._check(TokenType.IDENTIFIER)
                    and self._peek_next().type == TokenType.COLON
                ):
                    token = self._advance()
                    self._advance()  # colon
                    if token.lexeme in seen:
                        self.errors.append(
                            make_error(
                                "E901",
                                span=self._span(token),
                                detail=f"Duplicate named argument '{token.lexeme}'",
                            )
                        )
                    seen.add(token.lexeme)
                    names.append(token.lexeme)
                elif names:
                    self.errors.append(
                        make_error(
                            "E901",
                            span=self._current_span(),
                            detail="Positional argument follows a named argument",
                        )
                    )
                args.append(self._parse_expr())
                if not self._match(TokenType.COMMA):
                    break
        self._expect(TokenType.RPAREN, "E901", detail="Expected ')' after arguments")
        return args, tuple(names)

    def _parse_call_suffix(self, callee: Expr) -> Expr:
        self._advance()  # consume (
        args, names = self._parse_call_arguments()
        return CallExpr(
            callee=callee,
            args=args,
            arg_names=names,
            span=(
                callee.span[0],
                callee.span[1],
                self._previous().line,
                self._previous().col + 1,
            ),
        )

    def _parse_guard_expr(self) -> GuardExpr:
        start = self._advance()  # thirst
        expr = self._parse_expr()
        self._expect(
            TokenType.QUENCH, "E901", detail="Expected 'quench' after guard expression"
        )
        condition = self._parse_expr()
        return GuardExpr(expr=expr, condition=condition, span=self._span(start))

    # === Precedence Table ===

    # Binding power for prefix unary negation (-). Above multiplicative (7) so
    # the operand is just the primary plus its member/call suffixes (DOT/LPAREN
    # are 9, still tighter), never a trailing binary chain: -2 * 3 is (-2) * 3.
    UNARY_PRECEDENCE = 8
    # Binding power for logical `not`. At the `and` level (4) so the operand
    # grabs comparisons/arithmetic (>= 5) but not `and`/`or`.
    NOT_PRECEDENCE = 4

    def _get_precedence(self, left: Expr) -> int:
        """Return precedence of the current token (higher = binds tighter)."""
        token = self._peek()
        if (
            token.type == TokenType.IDENTIFIER
            and token.lexeme == "is"
            and token.line == left.span[2]
        ):
            return 5
        return self._precedence_map().get(token.type, 0)

    def _precedence_map(self) -> dict[TokenType, int]:
        return {
            TokenType.ASSIGN: 1,
            TokenType.EQ: 1,
            TokenType.PIPE: 2,
            TokenType.THIRST: 2,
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
            TokenType.ARROW: 8,
            TokenType.PIPEPIPE: 8,
            TokenType.HATHAT: 8,
            TokenType.DOT: 9,
            TokenType.LPAREN: 9,
            TokenType.LBRACKET: 9,
        }

    def _peek_next(self, n: int = 1) -> Token:
        """Look ahead n tokens without consuming."""
        idx = self.current + n
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

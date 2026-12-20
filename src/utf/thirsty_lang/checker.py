"""
Thirsty-Lang Type Checker / Semantic Analyzer
Lexical scoping, type checking, governance validation, and error reporting.
"""

from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import replace
from enum import Enum
from typing import cast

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
    TokenType,
    TypeAliasDecl,
    TypeTest,
    UnaryOp,
    VariableDecl,
    WhileStmt,
    YieldStmt,
    comprehension_clauses,
)
from utf.thirsty_lang.async_dns import MODULE as ASYNC_DNS_MODULE
from utf.thirsty_lang.async_https import MODULE as ASYNC_HTTPS_MODULE
from utf.thirsty_lang.binary_codec import MODULE as BINARY_MODULE
from utf.thirsty_lang.call_arguments import argument_order, validate_defaults
from utf.thirsty_lang.casing_tools import MODULE as CASING_MODULE
from utf.thirsty_lang.control_flow_instructions import (
    BranchInstruction,
    CleanupInstruction,
    ControlFlowInstruction,
    CStyleForInstruction,
    ForEachInstruction,
    LoopTransferInstruction,
    MatchCase,
    MatchInstruction,
    RecoveryHandler,
    ReturnInstruction,
    SpillageInstruction,
    ThrowInstruction,
    TimesInstruction,
    WhileInstruction,
    YieldInstruction,
)
from utf.thirsty_lang.diagnostics import Diagnostic, make_error
from utf.thirsty_lang.dns_tools import MODULE as DNS_MODULE
from utf.thirsty_lang.effect_bounds import (
    EffectBound,
    checked_effects,
    intersect_effects,
)
from utf.thirsty_lang.effect_instructions import (
    EffectInstruction,
    ImportModule,
    ReadStdin,
    WriteStdout,
)
from utf.thirsty_lang.execution import resolve_execution_mode
from utf.thirsty_lang.expression_instructions import (
    BinaryInstruction,
    CombineInstruction,
    ComprehensionClauseInstruction,
    CondenseInstruction,
    DictComprehensionInstruction,
    DictLiteralEntry,
    DictLiteralInstruction,
    DripInstruction,
    EvaporateInstruction,
    ExpressionInstruction,
    FloodInstruction,
    GuardExpressionInstruction,
    IndexInstruction,
    MemberInstruction,
    QuenchedLiteralInstruction,
    ReservoirComprehensionInstruction,
    ReservoirLiteralInstruction,
    ResultLiteralInstruction,
    SetComprehensionInstruction,
    SliceInstruction,
    TypeTestInstruction,
    UnaryInstruction,
)
from utf.thirsty_lang.flow_facts import (
    GuardFacts,
    TypeGuard,
    branch_continuation,
    guard_facts,
    merge_facts,
)
from utf.thirsty_lang.generator_support import generator_paths
from utf.thirsty_lang.grapheme_tools import MODULE as GRAPHEME_MODULE
from utf.thirsty_lang.grapheme_tools import signature as grapheme_signature
from utf.thirsty_lang.https_stream import MODULE as HTTPS_STREAM_MODULE
from utf.thirsty_lang.https_tools import MODULE as HTTPS_MODULE
from utf.thirsty_lang.invocation_instructions import (
    CallInstruction,
    InvocationInstruction,
    PipelineInstruction,
)
from utf.thirsty_lang.js_input import FILE_CHUNKS_MODULE, FILE_LINES_MODULE
from utf.thirsty_lang.lambda_results import infer_lambda_result
from utf.thirsty_lang.range_value import RANGE_MODULE
from utf.thirsty_lang.task_operations import MODULE as TASK_OPERATIONS_MODULE
from utf.thirsty_lang.task_scope import MAX_PENDING_TASKS
from utf.thirsty_lang.timezone_tools import MODULE as TIMEZONE_MODULE
from utf.thirsty_lang.typesys import (
    MAX_POSITIONAL_TUPLE_ITEMS,
    TYPE_TEST_TARGETS,
    AnyType,
    BoolType,
    BytesType,
    ConstructorType,
    DecimalType,
    DictType,
    EnumType,
    ErrorType,
    FloatType,
    FountainConstructorType,
    FountainType,
    FunctionType,
    FunctionUnionType,
    InterfaceType,
    IntType,
    ModuleType,
    PositionalTupleType,
    QuenchedType,
    RangeType,
    ReservoirType,
    ResultType,
    SetType,
    StringType,
    StructType,
    TaskJoinType,
    TaskType,
    TupleType,
    Type,
    TypeAlias,
    UnfoldType,
    UnknownTypeName,
    ValueChoiceType,
    VoidType,
    compile_type_alias,
    is_assignable,
    is_portable_key_type,
    narrow_type_test,
    type_from_name,
    type_to_string,
    unify,
)
from utf.thirsty_lang.unfold_value import UNFOLD_MODULE
from utf.thirsty_lang.url_tools import MODULE as URL_MODULE
from utf.thirsty_lang.write_instructions import (
    AssignValue,
    DeclareSymbol,
    DeclareVariable,
    IndexDestination,
    MemberDestination,
    WriteDestination,
    WriteInstruction,
)

_SCALAR_LITERALS = (IntLiteral, FloatLiteral, StringLiteral, BoolLiteral, NoneLiteral)


def _closed_literal(expr: Expr) -> bool:
    """Whether a literal allocates all its collection children itself."""
    if isinstance(expr, ArrayLiteral):
        return all(_closed_literal(item) for item in expr.elements)
    if isinstance(expr, DictLiteral):
        return all(
            isinstance(key, _SCALAR_LITERALS) and _closed_literal(value)
            for key, value in expr.items
        )
    return isinstance(expr, _SCALAR_LITERALS)


def _plain_read(expr: Expr) -> bool:
    if isinstance(expr, Subscript):
        return _plain_read(expr.obj) and _plain_read(expr.index)
    if isinstance(expr, BinaryOp):
        return _plain_read(expr.left) and _plain_read(expr.right)
    return isinstance(expr, Identifier) or _closed_literal(expr)


def _callee_label(callee: Expr | str) -> str:
    """Identify the call without serializing source expressions into diagnostics."""
    if isinstance(callee, str):
        return callee
    if isinstance(callee, Identifier):
        return callee.name
    if isinstance(callee, MemberAccess):
        if isinstance(callee.obj, Identifier):
            return f"{callee.obj.name}.{callee.member}"
        return callee.member
    if isinstance(callee, Subscript):
        if isinstance(callee.obj, Identifier):
            return f"{callee.obj.name}[...]"
        return "indexed value"
    if isinstance(callee, GeneratorExpr):
        return "anonymous generator"
    if isinstance(callee, LambdaExpr):
        return "anonymous function"
    return "selected callable"


def _alternatives(value: Type) -> tuple[Type, ...]:
    return value.alternatives if isinstance(value, ValueChoiceType) else (value,)


def _join_types(values: list[Type]) -> Type:
    result = values[0] if values else AnyType()
    for value in values[1:]:
        result = unify(result, value)
    return result


def _literal_integer(expr: Expr) -> int | None:
    if isinstance(expr, IntLiteral):
        return expr.value
    if (
        isinstance(expr, UnaryOp)
        and expr.op is TokenType.MINUS
        and isinstance(expr.operand, IntLiteral)
    ):
        return -expr.operand.value
    return None


def _tuple_shape(items: list[Type]) -> TupleType:
    if 2 <= len(items) <= MAX_POSITIONAL_TUPLE_ITEMS:
        return PositionalTupleType(items)
    return TupleType(_join_types(items))


def _slice_tuple_shape(
    sequence: PositionalTupleType, bounds: tuple[Expr | None, ...]
) -> TupleType:
    indices: list[int | None] = []
    for bound in bounds:
        if bound is None or isinstance(bound, NoneLiteral):
            indices.append(None)
            continue
        value = _literal_integer(bound)
        if value is None:
            return TupleType(sequence.item_type)
        indices.append(value)
    start, stop, step = indices
    if step == 0:
        return TupleType(sequence.item_type)
    return _tuple_shape(sequence.type_args[start:stop:step])


def _edit_distance(s1: str, s2: str) -> int:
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
    return [c for c in candidates if _edit_distance(name, c) <= max_dist]


class Scope:
    """A lexical scope with variable bindings and type information."""

    def __init__(self, parent: "Scope | None" = None, *, deferred: bool = False):
        self.parent = parent
        self.deferred = deferred
        self.bindings: dict[str, dict] = {}  # name -> {type, is_mut, kind}
        self.assumptions: dict[str, dict] = {}
        self.pending_bindings: set[str] = set()
        self.saved_assignments: set[object] | None = None

    def declare(self, name: str, info: dict) -> bool:
        """Declare a new binding. Returns False if already declared in this scope."""
        if name in self.bindings:
            return False
        self.assumptions.pop(name, None)
        self.bindings[name] = info
        return True

    def lookup(self, name: str, *, current_activation: bool = False) -> dict | None:
        """Resolve declarations, keeping guard facts inside their execution scope."""
        scope: Scope | None = self
        include_assumptions = True
        while scope is not None:
            if include_assumptions and name in scope.assumptions:
                return scope.assumptions[name]
            if name in scope.bindings:
                return scope.bindings[name]
            # A branch proof applies to one execution of the enclosing scope.
            if scope.deferred:
                if current_activation:
                    return None
                include_assumptions = False
            scope = scope.parent
        return None

    def pending_capture(self, name: str, *, deferred: bool = False) -> bool:
        """Whether a delayed read or write could reach a different declaration."""
        scope: Scope | None = self
        while scope is not None:
            if deferred and name in scope.pending_bindings:
                return True
            if name in scope.bindings:
                return False
            deferred = deferred or scope.deferred
            scope = scope.parent
        return False

    def is_mutable(self, name: str) -> bool:
        info = self.lookup(name)
        return info is not None and info.get("is_mut", False)


class Checker:
    """Semantic analysis and type checking for Thirsty-Lang AST."""

    def __init__(
        self,
        effect_warnings: bool = False,
        *,
        mode: str | None = None,
        allow_ungoverned: bool = False,
        annotation_leaves: dict[tuple[int, str], dict[str, Type]] | None = None,
        alias_annotations: dict[tuple[int, str], Type] | None = None,
        source_imports: dict[int, ModuleType] | None = None,
        resolved_annotations: dict[tuple[int, str], Type] | None = None,
        callable_effects: dict[int, EffectBound | None] | None = None,
        effect_instructions: dict[int, EffectInstruction] | None = None,
        invocation_instructions: dict[int, InvocationInstruction] | None = None,
        control_flow_instructions: dict[int, ControlFlowInstruction] | None = None,
        write_instructions: dict[int, WriteInstruction] | None = None,
        expression_instructions: dict[int, ExpressionInstruction] | None = None,
    ):
        self.scope = Scope()
        self._annotation_leaves = annotation_leaves
        self._factory_reads: dict[int, FountainConstructorType] = {}
        self._alias_annotations = alias_annotations
        self._resolved_annotations = resolved_annotations
        self._callable_effects = callable_effects
        self._effect_instructions = effect_instructions
        self._invocation_instructions = invocation_instructions
        self._control_flow_instructions = control_flow_instructions
        self._write_instructions = write_instructions
        self._expression_instructions = expression_instructions
        self._collecting_predicate_facts = False
        self._type_aliases: dict[str, TypeAlias] = {}
        self._type_guards: dict[int, TypeGuard] = {}
        self._alias_declarations: dict[int, TypeAlias | None] = {}
        self._source_imports = source_imports
        self.errors: list[Diagnostic] = []
        self.current_function_return_type: Type | None = None
        self._lambda_values: dict[int, Type] | None = None
        self._generator_item_type: Type | None = None
        self._effect_bound: EffectBound | None = None
        self._requested_mode = mode
        self._allow_ungoverned = allow_ungoverned
        _, self.in_governed_mode = resolve_execution_mode(
            mode=mode, allow_ungoverned=allow_ungoverned
        )
        self.imported_names: dict[str, str] = {}  # alias -> module_path
        self._hoisted: set = set()  # top-level fn/class names
        self._governed_names: set = set()  # governed function names
        self._prechecked_nominals: set[int] = set()
        self.effect_warnings = effect_warnings
        self._literal_shapes: dict[str, Expr] = {}
        self._assigned: set[object] = set()

    def enter_scope(self, *, deferred: bool = False):
        self._literal_shapes.clear()
        self.scope = Scope(self.scope, deferred=deferred)
        if deferred:
            self.scope.saved_assignments = self._assigned
            self._assigned = self._assigned.copy()

    def exit_scope(self):
        self._literal_shapes.clear()
        if self.scope.parent:
            if self.scope.saved_assignments is not None:
                self._assigned = self.scope.saved_assignments
            else:
                self._assigned.difference_update(
                    info["assignment"]
                    for info in self.scope.bindings.values()
                    if "assignment" in info
                )
            self.scope = self.scope.parent

    @contextmanager
    def _isolated_assignments(self):
        previous = self._assigned
        self._assigned = previous.copy()
        try:
            yield
        finally:
            self._assigned = previous

    def check_all(self, ast: Program) -> list[Diagnostic]:
        """Type-check an entire Program AST."""
        from utf.thirsty_lang.source_limits import (
            BoundedDiagnostics,
            SourceLimitError,
            check_ast_bounds,
        )

        self.errors = BoundedDiagnostics()
        self._factory_reads.clear()
        if self._resolved_annotations is not None:
            self._resolved_annotations.clear()
        if self._callable_effects is not None:
            self._callable_effects.clear()
        if self._effect_instructions is not None:
            self._effect_instructions.clear()
        if self._invocation_instructions is not None:
            self._invocation_instructions.clear()
        if self._control_flow_instructions is not None:
            self._control_flow_instructions.clear()
        if self._write_instructions is not None:
            self._write_instructions.clear()
        if self._expression_instructions is not None:
            self._expression_instructions.clear()
        try:
            check_ast_bounds(ast)
            return self._check_all(ast)
        except (SourceLimitError, RecursionError) as error:
            detail = (
                str(error)
                if isinstance(error, SourceLimitError)
                else "checker recursion limit"
            )
            self.errors = [make_error("E902", span=ast.span, detail=detail)]
            return self.errors

    def _check_all(self, ast: Program) -> list[Diagnostic]:
        self.scope.assumptions.clear()
        self._literal_shapes.clear()
        self._assigned.clear()
        self._prechecked_nominals = set()
        if getattr(ast, "parse_failed", False):
            self.errors.append(
                make_error("E901", span=ast.span, detail="module failed to parse")
            )
            return self.errors
        try:
            _, self.in_governed_mode = resolve_execution_mode(
                ast.header.mode if ast.header else None,
                self._requested_mode,
                allow_ungoverned=self._allow_ungoverned,
            )
        except (TypeError, ValueError) as error:
            self.errors.append(make_error("E901", span=ast.span, detail=str(error)))
            return self.errors
        from utf.thirsty_lang.shield_profile import (
            ShieldProfileError,
            checked_body,
            module_shield,
        )

        shield = module_shield(ast)
        if shield is not None:
            try:
                checked_body(shield)
            except ShieldProfileError as error:
                self.errors.append(Diagnostic("E901", str(error), error.span, "error"))
            return self.errors
        # Register mode
        if ast.header:
            # Register module name
            self.scope.declare(
                "__module__", {"type": StringType(), "is_mut": False, "kind": "module"}
            )
        # Register builtins
        self._register_builtins()
        # Hoist top-level function/class names so forward references resolve.
        self._hoist_declarations(ast.stmts)
        self._type_aliases.clear()
        self._check_statements(ast.stmts, module=True)
        if self.effect_warnings:
            from utf.thirsty_lang.proof_obligations import (
                effect_warning_diagnostics,
            )

            self.errors.extend(effect_warning_diagnostics(ast))
        return self.errors

    def module_type(self, name: str) -> ModuleType:
        """Describe the final top-level namespace of this checked module instance."""
        exports: dict[str, Type] = {}
        for binding, info in self.scope.bindings.items():
            if info["kind"] == "builtin" or binding == "__module__":
                continue
            descriptor = info["type"]
            if info.get("is_mut") and isinstance(descriptor, FountainConstructorType):
                descriptor = AnyType()
            if "assignment" in info and info["assignment"] not in self._assigned:
                descriptor = unify(descriptor, VoidType())
            exports[binding] = descriptor
        return ModuleType(name, exports, import_identity=object())

    def _hoist_declarations(self, stmts):
        """Pre-declare top-level functions/classes (enables forward references
        and mutual recursion) and record which functions are governed."""
        self._hoisted = set()
        self._governed_names = set()
        # Register nominal identities before resolving any function signature.
        # Struct placeholders allow recursive/forward field annotations to
        # refer to the same descriptor later populated below. Runtime order
        # is unchanged: this is compile-time type information only.
        nominals: dict[int, Type] = {}
        nominal_names: set[str] = set()
        for stmt in stmts:
            if isinstance(stmt, (EnumDecl, StructDecl, InterfaceDecl, ClassDecl)):
                nominal_names.add(stmt.name)
                descriptor = self._declare_nominal(stmt)
                if descriptor is not None:
                    nominals[id(stmt)] = descriptor
        visible_nominals: dict[str, Type] = {}
        for stmt in stmts:
            if id(stmt) in nominals:
                visible_nominals[stmt.name] = nominals[id(stmt)]
            elif isinstance(stmt, TypeAliasDecl):
                self._alias_declarations[id(stmt)] = None
                try:
                    if stmt.name in nominal_names:
                        raise ValueError(f"duplicate type name '{stmt.name}'")
                    alias = compile_type_alias(
                        stmt.name,
                        stmt.parameters,
                        stmt.target,
                        nominals=visible_nominals,
                        aliases=self._type_aliases,
                    )
                except ValueError as exc:
                    self.errors.append(
                        make_error("E026", span=stmt.span, detail=str(exc))
                    )
                else:
                    self._alias_declarations[id(stmt)] = alias
                    self._type_aliases[stmt.name] = alias
        # An earlier function body can construct a later fountain. Its initializer
        # sees the immutable aliases available where the fountain is declared.
        # Keep those aliases separate from the ordinary expression scope.
        factory_scope = Scope(self.scope)
        for stmt in stmts:
            if isinstance(stmt, (ImportStmt, VariableDecl)):
                self._record_factory_alias(factory_scope, stmt)
            elif isinstance(stmt, EnumDecl) and not stmt.payloads:
                self._check_enum_decl(stmt)
                self._prechecked_nominals.add(id(stmt))
            elif isinstance(stmt, (EnumDecl, StructDecl, InterfaceDecl, ClassDecl)):
                # Populate forward fields and initializer signatures provisionally. The actual
                # declaration is checked again in source order, after preceding
                # constructor aliases exist. Report its diagnostics there once.
                diagnostics = self.errors
                self.errors = []
                try:
                    if isinstance(stmt, EnumDecl):
                        self._check_enum_decl(stmt)
                    elif isinstance(stmt, StructDecl):
                        self._check_struct_decl(stmt)
                    elif isinstance(stmt, ClassDecl):
                        if id(stmt) in nominals:
                            self._bind_fountain_signature(
                                stmt, forward_scope=factory_scope
                            )
                    else:
                        self._check_interface_decl(stmt)
                finally:
                    self.errors = diagnostics
        for stmt in stmts:
            name = getattr(stmt, "name", None)
            if isinstance(stmt, (FunctionDecl, GovernedFunctionDecl)):
                if name in self._hoisted:
                    self.errors.append(make_error("E010", span=stmt.span, name=name))
                    continue
                # Register the real signature (param + return types) so that
                # forward references, self-recursion, and mutual recursion all
                # see the correct arity while bodies are being checked. Resolve
                # earlier source aliases in the declaration pass below.
                param_types = [
                    (
                        self._resolve_type(ptype, stmt, provisional=True)
                        if ptype
                        else AnyType()
                    )
                    for _pname, ptype in stmt.params
                ]
                # No explicit return type → gradual default of Any (not Void),
                # so a value-returning un-annotated function flows into typed
                # operators and self-recursion type-checks. (review F2)
                default = UnfoldType() if isinstance(stmt, GeneratorDecl) else AnyType()
                ret_type = (
                    self._resolve_type(stmt.return_type, stmt, provisional=True)
                    if stmt.return_type
                    else default
                )
                if not self.scope.declare(
                    stmt.name,
                    {
                        "type": FunctionType(
                            param_types,
                            ret_type,
                            checked_effects(stmt.effects),
                            tuple(name for name, _ in stmt.params),
                            (
                                len(stmt.params) - len(stmt.defaults)
                                if stmt.defaults
                                else None
                            ),
                        ),
                        "is_mut": False,
                        "kind": "function",
                    },
                ):
                    self.errors.append(make_error("E010", span=stmt.span, name=name))
                    continue
                self._hoisted.add(name)
                if isinstance(stmt, GovernedFunctionDecl):
                    self._governed_names.add(name)

    def _register_builtins(self):
        builtins = [
            "length",
            "contains",
            "split",
            "abs",
            "min",
            "max",
            "push",
            "pop",
            "size",
            "get",
            "flood",
            "condense",
            "evaporate",
            "strain",
            "transmute",
            "distill",
            "pour",
            "sip",
            "print",
        ]
        for name in builtins:
            self.scope.declare(
                name, {"type": AnyType(), "is_mut": False, "kind": "builtin"}
            )

    def _literal_slot(self, expr: Expr) -> Expr | None:
        if isinstance(expr, Identifier):
            return self._literal_shapes.get(expr.name)
        if isinstance(expr, (ArrayLiteral, DictLiteral)) and _closed_literal(expr):
            return expr
        if not isinstance(expr, Subscript) or not isinstance(
            expr.index, _SCALAR_LITERALS
        ):
            return None
        parent = self._literal_slot(expr.obj)
        key = None if isinstance(expr.index, NoneLiteral) else expr.index.value
        if isinstance(parent, ArrayLiteral) and type(key) is int:
            if -len(parent.elements) <= key < len(parent.elements):
                return parent.elements[key]
        if isinstance(parent, DictLiteral):
            for slot, value in parent.items:
                if isinstance(slot, NoneLiteral) and key is None:
                    return value
                if (
                    isinstance(
                        slot, (IntLiteral, FloatLiteral, StringLiteral, BoolLiteral)
                    )
                    and slot.value == key
                ):
                    return value
        return None

    def _check_stmt(self, stmt: Stmt) -> GuardFacts | None:
        # Calls, escaping effects, unknown writes and control-flow joins end the
        # straight-line facts about literal positions. A same-kind scalar write
        # at a known position preserves the slot's type.
        if self._literal_shapes:
            if isinstance(stmt, (ExprStmt, VariableDecl, ReturnStmt, PourStmt)):
                read = (
                    stmt.expr
                    if isinstance(stmt, ExprStmt)
                    else (
                        stmt.init_expr if isinstance(stmt, VariableDecl) else stmt.value
                    )
                )
                keep = read is not None and _plain_read(read)
            elif isinstance(stmt, AssignStmt) and isinstance(stmt.target, Subscript):
                keep = isinstance(stmt.value, _SCALAR_LITERALS) and type(
                    self._literal_slot(stmt.target)
                ) is type(stmt.value)
            else:
                keep = False
            if not keep:
                self._literal_shapes.clear()
        if isinstance(stmt, VariableDecl):
            self._check_variable_decl(stmt)
        elif isinstance(stmt, FunctionDecl):
            self._check_function_decl(stmt)
        elif isinstance(stmt, ClassDecl):
            self._check_class_decl(stmt)
        elif isinstance(stmt, IfStmt):
            return self._check_if_stmt(stmt)
        elif isinstance(stmt, MatchStmt):
            return self._check_match_stmt(stmt)
        elif isinstance(stmt, WhileStmt):
            self._check_while_stmt(stmt)
        elif isinstance(stmt, CStyleForStmt):
            self._check_cstyle_for(stmt)
        elif isinstance(stmt, LoopControlStmt):
            if self._control_flow_instructions is not None:
                self._control_flow_instructions[id(stmt)] = LoopTransferInstruction(
                    stmt.operation
                )
            return None
        elif isinstance(stmt, ForStmt):
            self._check_for_stmt(stmt)
        elif isinstance(stmt, TimesStmt):
            self._check_times_stmt(stmt)
        elif isinstance(stmt, BlockStmt):
            return self._check_block(stmt)
        elif isinstance(stmt, ReturnStmt):
            self._check_return_stmt(stmt)
            return None
        elif isinstance(stmt, YieldStmt):
            expected = self._generator_item_type
            actual = self._check_expr(stmt.value)
            if expected is None:
                self._unsupported(stmt, "yield requires a generator")
            else:
                if self._control_flow_instructions is not None:
                    self._control_flow_instructions[id(stmt)] = YieldInstruction(
                        stmt.value, actual, expected
                    )
                if not self._is_expr_assignable(stmt.value, actual, expected):
                    self.errors.append(
                        make_error(
                            "E023",
                            span=stmt.span,
                            found=type_to_string(self._value_type(stmt.value, actual)),
                            expected=type_to_string(expected),
                        )
                    )
        elif isinstance(stmt, PourStmt):
            self._check_effect(stmt, *WriteStdout.effect)
            value_type = self._check_expr(stmt.value)
            if self._effect_instructions is not None:
                self._effect_instructions[id(stmt)] = WriteStdout(
                    stmt.value, value_type
                )
        elif isinstance(stmt, SipStmt):
            self._check_effect(stmt, *ReadStdin.effect)
            if isinstance(stmt.target, Identifier):
                self._check_assign_stmt(
                    AssignStmt(
                        target=stmt.target,
                        value=StringLiteral(value="", span=stmt.span),
                        span=stmt.span,
                    ),
                    record=False,
                )
                if self._effect_instructions is not None:
                    target = self.scope.lookup(stmt.target.name)
                    if target is not None:
                        self._effect_instructions[id(stmt)] = ReadStdin(
                            stmt.target, target.get("type", AnyType())
                        )
            else:
                self._check_expr(stmt.target)
        elif isinstance(stmt, AssignStmt):
            self._check_assign_stmt(stmt)
        elif isinstance(stmt, SymbolStmt):
            self._check_symbol_stmt(stmt)
        elif isinstance(stmt, ImportStmt):
            if stmt.module_path.startswith("thirst::"):
                self._check_effect(stmt, "import", stmt.module_path)
            self._check_import_stmt(stmt)
        elif isinstance(stmt, ExprStmt):
            self._record_lambda_value(stmt, self._check_expr(stmt.expr))
        elif isinstance(stmt, CascadeCall):
            self._record_lambda_value(stmt, self._check_expr(stmt))
        elif isinstance(stmt, SecurityBlock):
            reason = (
                "stdout shield must be the only top-level statement in an explicitly governed module"
                if stmt.block_type == "shield"
                else f"security block '{stmt.block_type}' has no enforcement implementation"
            )
            self._unsupported(
                stmt,
                reason,
            )
            with self._isolated_assignments():
                self._check_block(stmt.body)
        elif isinstance(stmt, SpillageStmt):
            return self._check_spillage_stmt(stmt)
        elif isinstance(stmt, CleanupStmt):
            return self._check_cleanup_stmt(stmt)
        elif isinstance(stmt, ThrowStmt):
            actual = self._check_expr(stmt.value)
            if self._control_flow_instructions is not None:
                self._control_flow_instructions[id(stmt)] = ThrowInstruction(
                    stmt.value, actual
                )
            return None
        elif isinstance(stmt, MorphDef):
            self._check_function_decl(stmt)
        elif isinstance(stmt, DefendStrat):
            self._unsupported(
                stmt, "defend strategies have no enforcement implementation"
            )
        elif isinstance(stmt, TypeAliasDecl):
            if id(stmt) not in self._alias_declarations:
                self._unsupported(stmt, "Type alias declarations require module scope")
            elif (alias := self._alias_declarations[id(stmt)]) is not None:
                self._type_aliases[stmt.name] = alias
        elif isinstance(stmt, EnumDecl):
            if id(stmt) not in self._prechecked_nominals:
                self._check_enum_decl(stmt)
        elif isinstance(stmt, StructDecl):
            if id(stmt) not in self._prechecked_nominals:
                self._check_struct_decl(stmt)
        elif isinstance(stmt, InterfaceDecl):
            if self.scope.parent is not None:
                self._unsupported(stmt, "Interface declarations require module scope")
            else:
                self._check_interface_decl(stmt)
        elif isinstance(stmt, GovernedFunctionDecl):
            self._check_governed_function_decl(stmt)
        elif isinstance(stmt, ShadowThirstMutation):
            if stmt.canonical_block:
                with self._isolated_assignments():
                    self._check_block(stmt.canonical_block)
        else:
            self._unsupported(stmt, f"unsupported statement: {type(stmt).__name__}")
        return {}

    def _check_effect(self, stmt: Stmt, action: str, target: str) -> None:
        if (
            self._effect_bound is not None
            and (action, target) not in self._effect_bound
        ):
            self._unsupported(
                stmt, f"Effect {action} {target} is outside the declared bound"
            )

    def _resolve_type(
        self,
        name: str,
        node: Stmt | Expr,
        *,
        deferred: bool = False,
        provisional: bool = False,
        forward_scope: Scope | None = None,
    ) -> Type:
        primitive = {
            "int": "Int",
            "float": "Float",
            "bool": "Bool",
            "string": "String",
            "bytes": "Bytes",
            "void": "Void",
            "any": "Any",
        }

        def resolve_leaf(leaf: str) -> Type | None:
            if self._reject_pending_capture(leaf, node, deferred=deferred):
                return ErrorType()
            info = (forward_scope or self.scope).lookup(leaf)
            value_type = info.get("type") if info else None
            if info and info.get("unresolved_source_type"):
                return AnyType()
            if isinstance(value_type, (ConstructorType, FountainConstructorType)):
                if info and info.get("is_mut"):
                    raise ValueError(
                        f"'{leaf}' is mutable. Use an immutable constructor alias in a type annotation"
                    )
                return value_type.instance_type
            if isinstance(value_type, FountainType):
                raise ValueError(f"'{leaf}' names an instance, not a nominal type")
            if isinstance(value_type, (EnumType, StructType, InterfaceType)) and info:
                if info.get("kind") not in ("enum", "struct", "interface"):
                    raise ValueError(f"'{leaf}' names an instance, not a nominal type")
            if isinstance(value_type, (FunctionUnionType, ValueChoiceType)) and any(
                isinstance(item, (ConstructorType, FountainConstructorType))
                for item in value_type.alternatives
            ):
                raise ValueError(f"'{leaf}' does not identify one nominal type")
            if info and isinstance(
                info.get("type"), (EnumType, StructType, InterfaceType)
            ):
                return cast(Type, info["type"])
            if leaf in primitive:
                return type_from_name(primitive[leaf])
            return None

        leaves: dict[str, Type] = {}
        used_alias = False

        def remember(leaf: str) -> Type | None:
            descriptor = resolve_leaf(leaf)
            if descriptor is not None and self._annotation_leaves is not None:
                leaves[leaf] = descriptor
            return descriptor

        def resolve_alias(base: str) -> TypeAlias | None:
            nonlocal used_alias
            alias = self._type_aliases.get(base)
            used_alias |= alias is not None
            return alias

        try:
            result = type_from_name(
                name,
                remember,
                require_known=not provisional,
                resolve_alias=resolve_alias,
            )
            key = (id(node), name)
            if self._annotation_leaves is not None:
                self._annotation_leaves[key] = leaves
            if used_alias and self._alias_annotations is not None:
                self._alias_annotations[key] = result
            if self._resolved_annotations is not None and not provisional:
                self._resolved_annotations[key] = result
            return result
        except UnknownTypeName as exc:
            self.errors.append(make_error("E026", span=node.span, detail=str(exc)))
            return ErrorType()
        except ValueError as exc:
            self.errors.append(
                Diagnostic(
                    "E901",
                    f"Invalid type annotation: {exc}",
                    node.span,
                    "error",
                )
            )
            return ErrorType()

    def _unsupported(self, node, reason: str):
        self.errors.append(Diagnostic("E901", reason, node.span, "error"))

    def _check_variable_decl(self, stmt: VariableDecl):
        expected = self._resolve_type(stmt.var_type, stmt) if stmt.var_type else None
        scope = self.scope
        if stmt.name in scope.bindings:
            self.errors.append(make_error("E010", span=stmt.span, name=stmt.name))
            if (
                self._collecting_predicate_facts
                and self._write_instructions is not None
            ):
                # Predicate code can be short-circuited at runtime. Visit this
                # initializer for lowering without installing a second binding.
                init = stmt.init_expr
                init_type = self._check_expr(init) if init is not None else None
                self._record_variable_declaration(
                    stmt, expected if expected is not None else ErrorType(), init_type
                )
            return
        binding_type = expected if expected is not None else AnyType()
        binding = {
            "type": binding_type,
            "is_mut": stmt.is_mut,
            "kind": "variable",
        }
        init = stmt.init_expr
        if init is None:
            if expected is not None and not isinstance(expected, (AnyType, VoidType)):
                binding["assignment"] = object()
            scope.declare(stmt.name, binding)
            self._record_variable_declaration(stmt, binding_type, None)
            return
        recursive = isinstance(init, LambdaExpr)
        pending = scope.pending_bindings
        if recursive:
            # Evaluating a direct lambda creates the function without calling it.
            scope.declare(stmt.name, binding)
        else:
            # Immediate reads see the enclosing binding. A closure inside this
            # initializer can run on either side of the new binding's installation.
            scope.pending_bindings = pending | {stmt.name}
        try:
            expr_type = (
                self._check_lambda(init, binding if expected is None else None)
                if isinstance(init, LambdaExpr)
                else self._check_expr(init)
            )
            if expected is not None and not self._is_expr_assignable(
                init, expr_type, expected
            ):
                self.errors.append(
                    make_error(
                        "E021",
                        span=stmt.span,
                        found=type_to_string(self._value_type(init, expr_type)),
                        expected=type_to_string(expected),
                    )
                )
        finally:
            scope.pending_bindings = pending
        if expected is not None:
            binding_type = expected
        else:
            constructor = self._fountain_constructor_reference(init)
            binding_type = constructor if constructor is not None else expr_type
        binding["type"] = binding_type
        if expected is None and not stmt.is_mut:
            if isinstance(init, Identifier):
                module_origin = self._stable_source_namespace(init)
                if module_origin is not None:
                    binding["source_namespace"] = module_origin
                origin = self.scope.lookup(init.name)
                if origin and origin.get("unresolved_source_type"):
                    binding["unresolved_source_type"] = True
            elif (
                isinstance(init, MemberAccess)
                and isinstance(init.obj, Identifier)
                and isinstance(self._stable_source_namespace(init.obj), AnyType)
            ):
                # A reference preflight cannot read the exports before import
                # authorization. The runtime must resolve the imported type.
                binding["unresolved_source_type"] = True
        if not recursive:
            scope.declare(stmt.name, binding)
        self._record_variable_declaration(stmt, binding_type, expr_type)
        if (
            expected is None
            and isinstance(init, (ArrayLiteral, DictLiteral))
            and _closed_literal(init)
        ):
            self._literal_shapes[stmt.name] = init

    def _record_variable_declaration(
        self, stmt: VariableDecl, binding_type: Type, initializer_type: Type | None
    ) -> None:
        if self._write_instructions is not None:
            self._write_instructions[id(stmt)] = DeclareVariable(
                stmt.name,
                stmt.var_type,
                binding_type,
                stmt.init_expr,
                initializer_type,
                stmt.is_mut,
            )

    def _check_lambda(
        self,
        expr: LambdaExpr,
        binding: dict | None = None,
        *,
        supplied_types: tuple[Type | None, ...] | None = None,
    ) -> FunctionType:
        param_types = [
            (
                self._resolve_type(annotation, expr, deferred=True)
                if annotation
                else AnyType()
            )
            for _, annotation in expr.params
        ]
        generator = isinstance(expr, GeneratorExpr)
        return_type = (
            self._resolve_type(expr.return_type, expr, deferred=True)
            if expr.return_type
            else (UnfoldType() if generator else AnyType())
        )
        item_type = None
        bound = None
        if isinstance(expr, GeneratorExpr):
            item_type = self._check_generator_item_type(expr, return_type)
            bound = checked_effects(expr.effects)
        if self._callable_effects is not None:
            self._callable_effects[id(expr)] = bound
        first_default = len(expr.params) - len(expr.defaults)
        signature = FunctionType(
            param_types,
            return_type,
            effects=bound,
            param_names=tuple(name for name, _ in expr.params),
            required=first_default if expr.defaults else None,
        )
        if binding is not None:
            binding["type"] = signature
        previous_return = self.current_function_return_type
        previous_item = self._generator_item_type
        previous_bound = self._effect_bound
        previous_values = self._lambda_values
        values: dict[int, Type] | None = (
            {} if not generator and expr.return_type is None else None
        )
        self._lambda_values = values
        self._generator_item_type = None
        self.enter_scope(deferred=True)
        try:
            for index, (name, annotation) in enumerate(expr.params):
                parameter_type = param_types[index]
                default_type = None
                if index >= first_default:
                    default_type = self._check_parameter_default(
                        expr.defaults[index - first_default], parameter_type
                    )
                if supplied_types is not None and annotation is None:
                    inferred = supplied_types[index]
                    if inferred is None:
                        inferred = default_type
                    if inferred is not None:
                        parameter_type = inferred
                        param_types[index] = inferred
                if not self.scope.declare(
                    name, {"type": parameter_type, "is_mut": False, "kind": "param"}
                ):
                    self.errors.append(make_error("E010", span=expr.span, name=name))
            self.current_function_return_type = (
                VoidType() if generator else return_type if values is None else None
            )
            self._generator_item_type = item_type
            self._effect_bound = intersect_effects(previous_bound, bound)
            self._check_block(expr.body)
        finally:
            self.current_function_return_type = previous_return
            self._generator_item_type = previous_item
            self._effect_bound = previous_bound
            self._lambda_values = previous_values
            self.exit_scope()
        if values is not None:
            # Recursive calls saw the provisional signature. Returning the
            # lambda itself must not make that signature self-referential.
            return replace(
                signature, return_type=infer_lambda_result(expr.body, values)
            )
        return signature

    def _check_generator_item_type(
        self, node: GeneratorDecl | GeneratorExpr, return_type: Type
    ) -> Type:
        try:
            generator_paths(node.body)
        except ValueError as error:
            self._unsupported(node, str(error))
        if isinstance(return_type, UnfoldType):
            return return_type.item_type
        self._unsupported(node, "A generator return type must be Unfold[T]")
        return AnyType()

    def _check_function_decl(
        self,
        stmt: FunctionDecl | GovernedFunctionDecl | MorphDef,
        *,
        member_scope: Scope | None = None,
        resolved_parameters: list[Type] | None = None,
    ):
        # A fountain's members are reached through the receiver at runtime.
        # Keep their declaration names out of the method's lexical environment.
        binding_scope = member_scope if member_scope is not None else self.scope
        already_hoisted = (
            member_scope is None
            and not isinstance(stmt, MorphDef)
            and binding_scope.parent is None
            and stmt.name in self._hoisted
            and stmt.name in binding_scope.bindings
        )
        if not already_hoisted:
            if not binding_scope.declare(
                stmt.name,
                {
                    "type": FunctionType([], AnyType()),
                    "is_mut": False,
                    "kind": "function",
                },
            ):
                self.errors.append(make_error("E010", span=stmt.span, name=stmt.name))
                return
        # Runtime contracts resolve signature types in the defining environment
        # when called, before parameters are bound.
        param_types = resolved_parameters
        if param_types is None:
            param_types = [
                self._resolve_type(ptype, stmt, deferred=True) if ptype else AnyType()
                for _, ptype in stmt.params
            ]
        generator = isinstance(stmt, GeneratorDecl)
        annotation = None if isinstance(stmt, MorphDef) else stmt.return_type
        ret_type = (
            self._resolve_type(annotation, stmt, deferred=True)
            if annotation
            else (UnfoldType() if generator else AnyType())
        )
        item_type = (
            self._check_generator_item_type(stmt, ret_type)
            if isinstance(stmt, GeneratorDecl)
            else None
        )
        bound = None if isinstance(stmt, MorphDef) else checked_effects(stmt.effects)
        if self._callable_effects is not None:
            self._callable_effects[id(stmt)] = bound
        # Recursive calls use the complete signature, including optional arguments.
        binding_scope.bindings[stmt.name] = {
            "type": FunctionType(
                param_types,
                ret_type,
                bound,
                tuple(name for name, _ in stmt.params),
                len(stmt.params) - len(stmt.defaults) if stmt.defaults else None,
            ),
            "is_mut": False,
            "kind": "function",
        }
        self.enter_scope(deferred=True)
        first_default = len(stmt.params) - len(stmt.defaults)
        for index, ((pname, _), parameter_type) in enumerate(
            zip(stmt.params, param_types, strict=True)
        ):
            if index >= first_default:
                self._check_parameter_default(
                    stmt.defaults[index - first_default], parameter_type
                )
            binding = {"type": parameter_type, "is_mut": False, "kind": "param"}
            if not self.scope.declare(pname, binding):
                self.errors.append(make_error("E010", span=stmt.span, name=pname))
        # Set return type context. No annotation → Any (gradual default), so
        # returns are unconstrained rather than forced to Void. (review F2)
        old_return_type = self.current_function_return_type
        old_item_type = self._generator_item_type
        self.current_function_return_type = VoidType() if generator else ret_type
        self._generator_item_type = item_type
        previous_bound = self._effect_bound
        self._effect_bound = intersect_effects(previous_bound, bound)
        if isinstance(stmt, GovernedFunctionDecl):
            if (
                self._resolved_annotations is not None
                or self._callable_effects is not None
                or self._invocation_instructions is not None
                or self._write_instructions is not None
                or self._expression_instructions is not None
            ):
                self._collect_governed_predicate_facts(stmt, ret_type)
            # The exit contract binds result in this environment after the body.
            self.scope.pending_bindings.add("result")
        try:
            self._check_block(stmt.body)
        finally:
            self._effect_bound = previous_bound
            self.current_function_return_type = old_return_type
            self._generator_item_type = old_item_type
            self.exit_scope()

    def _collect_governed_predicate_facts(
        self, stmt: GovernedFunctionDecl, result_type: Type
    ) -> None:
        # Predicate values and effects are still admitted at the runtime boundary.
        # Resolve typed syntax for lowering without turning a runtime verdict
        # into a new static check or applying predicate facts to the body.
        previous_errors = self.errors
        previous_shapes = self._literal_shapes
        previous_capture = self._collecting_predicate_facts
        self._collecting_predicate_facts = True
        self.errors = []
        self._literal_shapes = {}
        self.enter_scope(deferred=True)
        try:
            for predicate in (stmt.requires_expr, stmt.invariant_expr):
                if predicate is not None:
                    self._check_expr(predicate)
            if stmt.ensures_expr is not None:
                self.scope.declare(
                    "result", {"type": result_type, "is_mut": False, "kind": "result"}
                )
                self._check_expr(stmt.ensures_expr)
        finally:
            self.exit_scope()
            self._literal_shapes = previous_shapes
            self.errors = previous_errors
            self._collecting_predicate_facts = previous_capture

    def _check_parameter_default(self, default: Expr, expected: Type) -> Type:
        actual = self._check_expr(default)
        if not self._is_expr_assignable(default, actual, expected):
            self.errors.append(
                make_error(
                    "E021",
                    span=default.span,
                    found=type_to_string(self._value_type(default, actual)),
                    expected=type_to_string(expected),
                )
            )

        return actual

    def _value_type(self, expr: Expr | None, actual: Type) -> Type:
        """Recover stable factory reads only at the current value boundary.

        Resolve the read in its lexical scope, including comprehension clauses.
        Inferred mutable containers must never retain constructor identity.
        """
        if isinstance(expr, ReservoirComprehension) and isinstance(
            actual, ReservoirType
        ):
            member = self._value_type(expr.projection, actual.inner_type)
            return ReservoirType(member) if member is not actual.inner_type else actual
        if isinstance(expr, DictComprehension) and isinstance(actual, DictType):
            key = self._value_type(expr.key, actual.key_type)
            value = self._value_type(expr.value, actual.value_type)
            if key is not actual.key_type or value is not actual.value_type:
                return DictType(key, value)
        if isinstance(actual, AnyType) and expr is not None:
            return self._factory_reads.get(id(expr), actual)
        return actual

    def _is_expr_assignable(self, expr: Expr, actual: Type, expected: Type) -> bool:
        """Contextual construction may widen fresh values, never shared children."""
        actual = self._value_type(expr, actual)
        if isinstance(expected, ValueChoiceType):
            if not isinstance(
                expr,
                (
                    ArrayLiteral,
                    DictComprehension,
                    DictLiteral,
                    QuenchedLiteral,
                    ReservoirComprehension,
                    ResultLiteral,
                    SliceExpr,
                    CascadeCall,
                ),
            ):
                return is_assignable(actual, expected)
            # A fresh collection may use any compatible construction target.
            # Failed alternatives must not leak speculative diagnostics.
            for alternative in expected.alternatives:
                before = len(self.errors)
                if self._is_expr_assignable(expr, actual, alternative):
                    return True
                del self.errors[before:]
            return False
        pairs: list[tuple[Expr, Type]] = []
        if isinstance(expr, SliceExpr) and isinstance(expected, ReservoirType):
            # Slices copy their outer list only. A scalar element can widen,
            # but a child list/dict remains shared and must stay invariant.
            # Literal sources still check every element, without running bounds.
            source = self._check_expr(expr.obj)
            if isinstance(expr.obj, (ArrayLiteral, SliceExpr)):
                return self._is_expr_assignable(expr.obj, source, expected)
            if all(isinstance(item, ReservoirType) for item in _alternatives(source)):
                return all(
                    is_assignable(item.inner_type, expected.inner_type)
                    for item in _alternatives(source)
                    if isinstance(item, ReservoirType)
                )
            return is_assignable(actual, expected)
        elif isinstance(expr, QuenchedLiteral) and isinstance(expected, QuenchedType):
            if expr.value is None or isinstance(expr.value, NoneLiteral):
                return True
            pairs = [(expr.value, expected.inner_type)]
        elif isinstance(expr, ResultLiteral) and isinstance(expected, ResultType):
            payload = expected.ok_type if expr.is_ok else expected.err_type
            pairs = [(expr.value, payload)]
        elif (
            isinstance(expr, ReservoirComprehension)
            and isinstance(actual, ReservoirType)
            and isinstance(expected, ReservoirType)
        ):
            # The outer list is fresh; projected collection children can be shared.
            return is_assignable(actual.inner_type, expected.inner_type)
        elif isinstance(expr, ArrayLiteral) and isinstance(expected, ReservoirType):
            pairs = [(element, expected.inner_type) for element in expr.elements]
        elif (
            isinstance(expr, DictComprehension)
            and isinstance(actual, DictType)
            and isinstance(expected, DictType)
        ):
            # The map is fresh, but any collection key or value may still be shared.
            return is_assignable(actual.key_type, expected.key_type) and is_assignable(
                actual.value_type, expected.value_type
            )
        elif isinstance(expr, DictLiteral) and isinstance(expected, DictType):
            pairs = [(key, expected.key_type) for key, _ in expr.items]
            pairs += [(value, expected.value_type) for _, value in expr.items]
        elif isinstance(expr, CascadeCall):
            return self._is_expr_assignable(expr.expr, actual, expected)
        elif isinstance(expr, BinaryOp) and expr.op in (TokenType.AND, TokenType.OR):
            if not self._is_expr_assignable(
                expr.left, self._check_expr(expr.left), expected
            ):
                return False
            yes, no = self._guard_facts(expr.left)
            with self._under_guard(yes if expr.op == TokenType.AND else no):
                return self._is_expr_assignable(
                    expr.right, self._check_expr(expr.right), expected
                )
        else:
            return is_assignable(actual, expected)
        valid = True
        for element, element_expected in pairs:
            element_actual = self._check_expr(element)
            if not self._is_expr_assignable(element, element_actual, element_expected):
                valid = False
                self.errors.append(
                    make_error(
                        "E021",
                        span=element.span,
                        found=type_to_string(self._value_type(element, element_actual)),
                        expected=type_to_string(element_expected),
                    )
                )
        return valid

    def _record_factory_alias(
        self, scope: Scope, stmt: ImportStmt | VariableDecl
    ) -> None:
        """Follow only stable nominal names and source exports, without evaluation."""
        descriptor: Type | None = None
        if isinstance(stmt, ImportStmt):
            name = stmt.alias or stmt.module_path
            if self._source_imports is not None:
                descriptor = self._source_imports.get(id(stmt))
        else:
            if stmt.is_mut or stmt.var_type is not None:
                return
            name = stmt.name
            expr = stmt.init_expr
            if isinstance(expr, Identifier):
                binding = scope.lookup(expr.name)
                if binding and not binding.get("is_mut"):
                    descriptor = binding.get("type")
            elif isinstance(expr, MemberAccess) and isinstance(expr.obj, Identifier):
                binding = scope.lookup(expr.obj.name)
                namespace = binding.get("type") if binding else None
                if isinstance(namespace, ModuleType):
                    descriptor = namespace.exports.get(expr.member)
        if isinstance(
            descriptor, (ConstructorType, FountainConstructorType, ModuleType)
        ):
            scope.declare(
                name, {"type": descriptor, "is_mut": False, "kind": "variable"}
            )

    def _bind_fountain_signature(
        self, stmt: ClassDecl, *, forward_scope: Scope | None = None
    ) -> list[Type]:
        """Bind before checking fields and methods, including recursive calls."""
        factory = self.scope.bindings[stmt.name]["type"]
        initializer = next((m for m in stmt.methods if m.name == "init"), None)
        if initializer is None:
            factory.signature = FunctionType([], factory.instance_type, param_names=())
            return []

        params = initializer.params
        resolved = [
            (
                self._resolve_type(
                    annotation,
                    initializer,
                    deferred=True,
                    provisional=forward_scope is not None,
                    forward_scope=forward_scope,
                )
                if annotation
                else AnyType()
            )
            for _, annotation in params
        ]
        offset = 1 if params and params[0][0] in ("self", "this") else 0
        names = tuple(name for name, _ in params[offset:])
        # Invalid receiver defaults are diagnosed on the method itself.
        required = max(0, len(names) - len(initializer.defaults))
        factory.signature = FunctionType(
            resolved[offset:],
            factory.instance_type,
            param_names=names,
            required=required,
        )
        return resolved

    def _check_class_decl(self, stmt: ClassDecl):
        from utf.thirsty_lang.iteration_protocol import require_iterator_method

        iterator_method = None
        if isinstance(stmt, IterableFountainDecl):
            try:
                iterator_method = require_iterator_method(stmt)
            except ValueError as error:
                self._unsupported(stmt, str(error))
        initializer_types = None
        if self._declare_nominal(stmt) is None:
            self.errors.append(make_error("E010", span=stmt.span, name=stmt.name))
        else:
            initializer_types = self._bind_fountain_signature(stmt)
        members = Scope()
        self.enter_scope(deferred=True)
        for field_spec in stmt.fields:
            fname, ftype = field_spec[0], field_spec[1]
            t = self._resolve_type(ftype, stmt) if ftype else AnyType()
            if not members.declare(fname, {"type": t, "is_mut": True, "kind": "field"}):
                self.errors.append(make_error("E010", span=stmt.span, name=fname))
            default_expr = field_spec[2] if len(field_spec) > 2 else None
            if default_expr is not None:
                actual = self._check_expr(default_expr)
                if ftype and not self._is_expr_assignable(default_expr, actual, t):
                    self.errors.append(
                        make_error(
                            "E021",
                            span=default_expr.span,
                            found=type_to_string(
                                self._value_type(default_expr, actual)
                            ),
                            expected=type_to_string(t),
                        )
                    )
        self.exit_scope()
        for method in stmt.methods:
            params = method.params
            if (
                method.defaults
                and len(method.defaults) == len(params)
                and params[0][0] in ("self", "this")
            ):
                self._unsupported(method, "A receiver cannot have a parameter default")
            positional = (
                params[1:] if params and params[0][0] in ("self", "this") else params
            )
            if any(name == "this" for name, _ in positional):
                self._unsupported(
                    method, "Method parameter 'this' conflicts with the bound receiver"
                )
            if method.name == "init" and method.defaults:
                unavailable: tuple[str, ...] = ("this",)
                if positional is not params:
                    unavailable += (params[0][0],)
                try:
                    validate_defaults(
                        method.defaults, len(params), unavailable=unavailable
                    )
                except ValueError as error:
                    self._unsupported(method, str(error))
            self._check_function_decl(
                method,
                member_scope=members,
                resolved_parameters=(
                    initializer_types if method.name == "init" else None
                ),
            )
            if iterator_method is not None and method is iterator_method:
                signature = members.bindings[iterator_method.name]["type"]
                if isinstance(signature, FunctionType) and not isinstance(
                    signature.return_type, (UnfoldType, AnyType, ErrorType)
                ):
                    self._unsupported(method, "Iterable.iterate must return an Unfold")

    def _guard_facts(self, condition: Expr) -> tuple[GuardFacts, GuardFacts]:
        return guard_facts(condition, type_guards=self._type_guards)

    def _flow_assumptions(self, facts: GuardFacts) -> dict[str, dict]:
        assumptions: dict[str, dict] = {}
        for (name, kind), truth in facts.items():
            info = assumptions.get(name) or self.scope.lookup(
                name, current_activation=True
            )
            if (
                not info
                or info.get("is_mut")
                or info.get("kind") not in ("variable", "param", "loop_var")
            ):
                continue
            known = info.get("type")
            if not isinstance(known, Type):
                continue
            alternatives = _alternatives(known)
            if kind == "present":
                if not isinstance(known, ValueChoiceType):
                    continue
                selected = tuple(
                    item for item in alternatives if isinstance(item, VoidType) != truth
                )
                if selected and len(selected) < len(alternatives):
                    assumptions[name] = {
                        **info,
                        "type": (
                            selected[0]
                            if len(selected) == 1
                            else ValueChoiceType(selected)
                        ),
                    }
            elif isinstance(kind, TypeGuard):
                narrowed = narrow_type_test(self._read_type(info), kind.target, truth)
                assumptions[name] = {**info, "type": narrowed}
            else:
                results = tuple(
                    item for item in alternatives if not isinstance(item, VoidType)
                )
                if results and all(isinstance(item, ResultType) for item in results):
                    narrowed = (
                        results[0] if len(results) == 1 else ValueChoiceType(results)
                    )
                    assumptions[name] = {**info, "type": narrowed, "result_ok": truth}
        return assumptions

    @contextmanager
    def _under_guard(self, facts: GuardFacts):
        previous = self.scope
        assumptions = self._flow_assumptions(facts)
        if assumptions:
            self.scope = Scope(previous)
            self.scope.assumptions = assumptions
        try:
            yield
        finally:
            self.scope = previous

    def _check_condition(self, condition: Expr) -> Type:
        cond_type = self._check_expr(condition)
        if not isinstance(cond_type, (BoolType, AnyType)):
            self.errors.append(
                make_error("E024", span=condition.span, found=type_to_string(cond_type))
            )

        return cond_type

    def _check_if_stmt(self, stmt: IfStmt) -> GuardFacts | None:
        condition_type = self._check_condition(stmt.condition)
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = BranchInstruction(
                stmt.condition, condition_type, stmt.then_block, stmt.else_block
            )
        yes, no = self._guard_facts(stmt.condition)
        incoming = self._assigned.copy()
        after_then = self._check_block(stmt.then_block, yes)
        then_assigned = self._assigned
        self._assigned = incoming.copy()
        after_else = self._check_block(stmt.else_block, no) if stmt.else_block else {}
        if isinstance(stmt.condition, BoolLiteral):
            if stmt.condition.value:
                after_else = None
            else:
                after_then = None
        if after_then is None and after_else is None:
            self._assigned = incoming
        elif after_else is None:
            self._assigned = then_assigned
        elif after_then is not None:
            self._assigned.intersection_update(then_assigned)
        return branch_continuation(yes, no, after_then, after_else)

    def _check_match_stmt(self, stmt: MatchStmt) -> GuardFacts | None:
        subject = self._check_expr(stmt.subject)
        constructor = self._check_expr(stmt.constructor)
        domains: list[EnumType] = []
        dynamic_domain = False
        for option in _alternatives(constructor):
            if isinstance(option, ConstructorType) and isinstance(
                option.instance_type, EnumType
            ):
                domains.append(option.instance_type)
            elif isinstance(option, (AnyType, ErrorType)):
                dynamic_domain = True
            else:
                self._unsupported(
                    stmt.constructor, "match requires an enum constructor after 'as'"
                )
        if any(
            not isinstance(option, (EnumType, AnyType, ErrorType))
            or (
                isinstance(option, EnumType)
                and domains
                and not dynamic_domain
                and not any(is_assignable(option, domain) for domain in domains)
            )
            for option in _alternatives(subject)
        ):
            self._unsupported(
                stmt.subject, "match subject must be a value of the selected enum"
            )

        labels = {label for label, _ in stmt.cases}
        if len(labels) != len(stmt.cases):
            self._unsupported(stmt, "match contains duplicate case labels")
        for domain in domains:
            variants = set(domain.variants)
            if invalid := labels - variants:
                self._unsupported(
                    stmt,
                    f"Unknown cases in {domain.name}: {', '.join(sorted(invalid))}",
                )
            if missing := variants - labels:
                self._unsupported(
                    stmt,
                    f"Non-exhaustive match for {domain.name}: missing {', '.join(sorted(missing))}",
                )

        incoming = self._assigned.copy()
        normal_assignments: set[object] | None = None
        normal_facts: GuardFacts | None = None
        cases: list[MatchCase] = []
        for label, block in stmt.cases:
            bindings: list[tuple[str, Type]] | None = None
            self._assigned = incoming.copy()
            self._literal_shapes.clear()
            if label in stmt.bindings:
                bindings = []
                names = stmt.bindings[label]
                fields = [
                    tuple(domain.payloads.get(label, {}).values()) for domain in domains
                ]
                if any(len(payload) != len(names) for payload in fields):
                    self._unsupported(
                        block, f"Wrong number of payload bindings for case '{label}'"
                    )
                if len(names) != len(set(names)):
                    self._unsupported(
                        block, f"Duplicate payload binding in case '{label}'"
                    )
                self.enter_scope()
                try:
                    for slot, name in enumerate(names):
                        descriptor = (
                            _join_types([payload[slot] for payload in fields])
                            if fields
                            and not dynamic_domain
                            and all(slot < len(payload) for payload in fields)
                            else AnyType()
                        )
                        if self._control_flow_instructions is not None:
                            bindings.append((name, descriptor))
                        self.scope.declare(
                            name,
                            {"type": descriptor, "is_mut": False, "kind": "payload"},
                        )
                    after = self._check_block(block)
                    if after is not None:
                        after = {
                            key: value
                            for key, value in after.items()
                            if key[0] not in names
                        }
                finally:
                    self.exit_scope()
            else:
                after = self._check_block(block)
            if self._control_flow_instructions is not None:
                cases.append(
                    MatchCase(
                        label, block, tuple(bindings) if bindings is not None else None
                    )
                )
            if after is not None:
                if normal_assignments is None:
                    normal_assignments = self._assigned
                else:
                    normal_assignments.intersection_update(self._assigned)
                normal_facts = branch_continuation({}, {}, normal_facts, after)
        self._assigned = (
            normal_assignments if normal_assignments is not None else incoming
        )
        self._literal_shapes.clear()
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = MatchInstruction(
                stmt.subject, subject, stmt.constructor, constructor, tuple(cases)
            )
        return normal_facts

    def _check_spillage_stmt(self, stmt: SpillageStmt) -> GuardFacts | None:
        incoming = self._assigned.copy()
        after_body = self._check_block(stmt.body)
        recovery = None
        if not stmt.handlers:
            if self._control_flow_instructions is not None:
                self._control_flow_instructions[id(stmt)] = SpillageInstruction(
                    stmt.body, None
                )
            return None if after_body is None else {}
        continuing = [self._assigned] if after_body is not None else []
        for index, (error_var, handler) in enumerate(stmt.handlers):
            # An ordinary failure can occur before a write in the protected body.
            self._assigned = incoming.copy()
            self.enter_scope()
            binding_type = AnyType() if error_var is not None else None
            if error_var is not None:
                self.scope.declare(
                    error_var, {"type": binding_type, "is_mut": False, "kind": "error"}
                )
            after_handler = self._check_block(handler)
            self.exit_scope()
            # The first handler catches every ordinary exception. Still check
            # later handlers for diagnostics, but exclude them from the join.
            if index == 0:
                if self._control_flow_instructions is not None:
                    recovery = RecoveryHandler(error_var, binding_type, handler)
                if after_handler is not None:
                    continuing.append(self._assigned)
        self._assigned = set.intersection(*continuing) if continuing else incoming
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = SpillageInstruction(
                stmt.body, recovery
            )
        return {} if continuing else None

    def _check_cleanup_stmt(self, stmt: CleanupStmt) -> GuardFacts | None:
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = CleanupInstruction(
                stmt.body, stmt.finalizer
            )
        incoming = self._assigned.copy()
        after_body = self._check_block(stmt.body)
        normal = self._assigned
        self._assigned = incoming.copy()
        after_finalizer = self._check_block(stmt.finalizer)
        if after_body is None or after_finalizer is None:
            self._assigned = incoming
            return None
        self._assigned.update(normal)
        return {}

    def _check_while_stmt(self, stmt: WhileStmt) -> None:
        condition_type = self._check_condition(stmt.condition)
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = WhileInstruction(
                stmt.condition, condition_type, stmt.body
            )
        yes, _ = self._guard_facts(stmt.condition)
        with self._isolated_assignments():
            self._check_block(stmt.body, yes)

    def _check_cstyle_for(self, stmt: CStyleForStmt) -> None:
        self.enter_scope()
        try:
            self._check_stmt(stmt.initializer)
            condition_type = self._check_condition(stmt.condition)
            yes, _ = self._guard_facts(stmt.condition)
            with self._isolated_assignments():
                self._check_block(stmt.body, yes)
            # A continue may reach the update before any assignment in the body.
            with self._isolated_assignments(), self._under_guard(yes):
                self._check_stmt(stmt.update)
            if self._control_flow_instructions is not None:
                self._control_flow_instructions[id(stmt)] = CStyleForInstruction(
                    stmt.initializer,
                    stmt.condition,
                    condition_type,
                    stmt.update,
                    stmt.body,
                )
        finally:
            self.exit_scope()

    def _check_for_stmt(self, stmt: ForStmt) -> None:
        iterable_type, element_type = self._check_iteration(stmt.iterable)
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = ForEachInstruction(
                stmt.variable.name,
                stmt.iterable,
                iterable_type,
                element_type,
                stmt.body,
            )
        self.enter_scope()
        self.scope.declare(
            stmt.variable.name,
            {"type": element_type, "is_mut": False, "kind": "loop_var"},
        )
        with self._isolated_assignments():
            self._check_block(stmt.body)
        self.exit_scope()

    def _check_iteration(self, iterable: Expr) -> tuple[Type, Type]:
        iterable_type = self._check_expr(iterable)
        element_type = _join_types(
            [
                self._iterated_type(item, iterable)
                for item in _alternatives(iterable_type)
            ]
        )
        return iterable_type, element_type

    def _check_comprehension(
        self, expr: ReservoirComprehension | SetComprehension | DictComprehension
    ) -> ReservoirType | SetType | DictType:
        clauses = comprehension_clauses(expr)
        checked_clauses: list[ComprehensionClauseInstruction] = []
        instructions = self._expression_instructions

        def check_clause(index: int) -> ReservoirType | SetType | DictType:
            if index == len(clauses):
                if isinstance(expr, ReservoirComprehension):
                    return ReservoirType(self._check_expr(expr.projection))
                if isinstance(expr, SetComprehension):
                    member = self._check_expr(expr.projection)
                    if not isinstance(member, ErrorType) and not is_portable_key_type(
                        member
                    ):
                        self._unsupported(
                            expr.projection,
                            "Set members must be immutable collection keys",
                        )
                    return SetType(member)
                return DictType(
                    self._check_expr(expr.key), self._check_expr(expr.value)
                )

            clause = clauses[index]
            iterable_type, element_type = self._check_iteration(clause.iterable)
            self.enter_scope()
            try:
                self.scope.declare(
                    clause.variable,
                    {"type": element_type, "is_mut": False, "kind": "loop_var"},
                )
                with self._isolated_assignments():
                    facts: GuardFacts = {}
                    condition_type = None
                    if clause.condition is not None:
                        condition_type = self._check_condition(clause.condition)
                        facts, _ = self._guard_facts(clause.condition)
                    if instructions is not None:
                        checked_clauses.append(
                            ComprehensionClauseInstruction(
                                clause.variable,
                                clause.iterable,
                                iterable_type,
                                element_type,
                                clause.condition,
                                condition_type,
                            )
                        )
                    with self._under_guard(facts):
                        return check_clause(index + 1)
            finally:
                self.exit_scope()

        result = check_clause(0)
        if instructions is not None:
            if isinstance(expr, ReservoirComprehension):
                assert isinstance(result, ReservoirType)
                instructions[id(expr)] = ReservoirComprehensionInstruction(
                    tuple(checked_clauses), expr.projection, result
                )
            elif isinstance(expr, SetComprehension):
                assert isinstance(result, SetType)
                instructions[id(expr)] = SetComprehensionInstruction(
                    tuple(checked_clauses), expr.projection, result
                )
            else:
                assert isinstance(result, DictType)
                instructions[id(expr)] = DictComprehensionInstruction(
                    tuple(checked_clauses), expr.key, expr.value, result
                )
        return result

    def _iterated_type(self, iterable_type: Type, iterable: Expr) -> Type:
        element_type: Type = AnyType()
        if isinstance(iterable_type, ReservoirType):
            element_type = iterable_type.inner_type
        elif isinstance(iterable_type, DictType):
            element_type = iterable_type.key_type
        elif isinstance(iterable_type, (RangeType, BytesType)):
            element_type = IntType()
        elif isinstance(iterable_type, (SetType, TupleType, UnfoldType)):
            element_type = iterable_type.item_type
        elif isinstance(iterable_type, StringType):
            element_type = StringType()
        elif not isinstance(iterable_type, (AnyType, ErrorType, FountainType)):
            self.errors.append(
                make_error(
                    "E025", span=iterable.span, found=type_to_string(iterable_type)
                )
            )
        return element_type

    def _check_times_stmt(self, stmt: TimesStmt) -> None:
        # The runtime validates the count; the checker records its resolved type.
        count_type = self._check_expr(stmt.count)
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = TimesInstruction(
                stmt.count, count_type, stmt.body
            )
        with self._isolated_assignments():
            self._check_block(stmt.body)

    def _check_statements(
        self, statements: list[Stmt], *, module: bool = False
    ) -> GuardFacts | None:
        declarations: dict[str, Stmt] = {}
        for stmt in statements:
            if isinstance(stmt, (VariableDecl, MorphDef)):
                declarations[stmt.name] = stmt
            elif isinstance(stmt, ImportStmt):
                declarations[stmt.alias or stmt.module_path] = stmt
            elif isinstance(stmt, SymbolStmt):
                declarations[stmt.symbol_name] = stmt
            elif not module and isinstance(
                stmt,
                (FunctionDecl, GovernedFunctionDecl, ClassDecl, EnumDecl, StructDecl),
            ):
                # At module level these names already have hoisted descriptors.
                declarations[stmt.name] = stmt
        scope = self.scope
        previous = scope.pending_bindings
        scope.pending_bindings = previous | declarations.keys()
        names_by_statement = {id(stmt): name for name, stmt in declarations.items()}
        continuing: GuardFacts | None = {}
        try:
            for stmt in statements:
                name = names_by_statement.get(id(stmt))
                if name is not None and name not in previous:
                    scope.pending_bindings.remove(name)
                after = self._check_stmt(stmt)
                if after is None:
                    continuing = None
                elif continuing is not None and after:
                    scope.assumptions.update(self._flow_assumptions(after))
                    merge_facts(continuing, after)
        finally:
            scope.pending_bindings = previous
        return continuing

    def _check_block(
        self, stmt: Stmt, facts: GuardFacts | None = None
    ) -> GuardFacts | None:
        if isinstance(stmt, BlockStmt):
            assumptions = self._flow_assumptions(facts or {})
            self.enter_scope()
            self.scope.assumptions = assumptions
            try:
                after = self._check_statements(stmt.statements)
                if after is None:
                    return None
                # Facts about declarations in this block cannot describe a parent binding.
                return {
                    key: value
                    for key, value in after.items()
                    if key[0] not in self.scope.bindings
                }
            finally:
                self.exit_scope()
        else:
            with self._under_guard(facts or {}):
                return self._check_stmt(stmt)

    def _record_lambda_value(self, stmt: Stmt | Expr, actual: Type) -> None:
        if self._lambda_values is not None:
            self._lambda_values[id(stmt)] = actual

    def _check_return_stmt(self, stmt: ReturnStmt) -> None:
        value = stmt.value
        actual = self._check_expr(value) if value is not None else VoidType()
        self._record_lambda_value(stmt, actual)
        expected = self.current_function_return_type
        if self._control_flow_instructions is not None:
            self._control_flow_instructions[id(stmt)] = ReturnInstruction(
                value, actual, expected
            )
        if expected is None:
            return
        matches = (
            self._is_expr_assignable(value, actual, expected)
            if value is not None
            else isinstance(expected, VoidType)
        )
        if not matches:
            self.errors.append(
                make_error(
                    "E023",
                    span=stmt.span,
                    found=type_to_string(self._value_type(value, actual)),
                    expected=type_to_string(expected),
                )
            )

    def _check_assign_stmt(self, stmt: AssignStmt, *, record: bool = True) -> None:
        before = len(self.errors)
        instructions = self._write_instructions if record else None
        destination: WriteDestination | None = None
        actual = self._check_expr(stmt.value)
        self._record_lambda_value(stmt, actual)
        expected: Type = AnyType()
        expected_types: list[Type] | None = None
        assignment = None
        if isinstance(stmt.target, Identifier):
            name = stmt.target.name
            pending = self._reject_pending_capture(name, stmt.target)
            info = None if pending else self.scope.lookup(name)
            if info is None:
                if not pending:
                    # Check "did you mean?"
                    all_names = list(self.scope.bindings.keys()) if self.scope else []
                    s: Scope | None = self.scope
                    while s:
                        all_names.extend(s.bindings.keys())
                        s = s.parent
                    suggestions = _nearest_match(name, all_names)
                    msg = f"Unknown identifier: '{name}'"
                    if suggestions:
                        msg += f" Did you mean: {', '.join(suggestions)}?"
                    self.errors.append(Diagnostic("E011", msg, stmt.span, "error"))
                if instructions is not None:
                    instructions[id(stmt)] = AssignValue(
                        stmt.target, stmt.value, actual, (ErrorType(),)
                    )
                return
            if not info.get("is_mut", False):
                self.errors.append(make_error("E020", span=stmt.span, name=name))
            expected = info.get("type", AnyType())
            assignment = info.get("assignment")
            if instructions is not None:
                destination = stmt.target
        elif isinstance(stmt.target, SliceExpr):
            self._unsupported(stmt.target, "Slice assignment is not supported")
            self._check_expr(stmt.target)
            return
        elif isinstance(stmt.target, Subscript):
            collection_type, index_type, expected_types = self._subscript_targets(
                stmt.target, assignment=True
            )
            if instructions is not None:
                destination = IndexDestination(
                    stmt.target.obj, collection_type, stmt.target.index, index_type
                )
        elif isinstance(stmt.target, MemberAccess):
            object_type = self._check_expr(stmt.target.obj)
            expected_types = []
            for item in _alternatives(object_type):
                prior = len(self.errors)
                member = self._check_member_type(item, stmt.target, assignment=True)
                # Only a resolved field imposes a value type. Error is also a
                # real guest type, so distinguish it by the lookup diagnostic.
                if len(self.errors) == prior:
                    expected_types.append(member)
            if instructions is not None:
                destination = MemberDestination(
                    stmt.target.obj, object_type, stmt.target.member
                )
        else:
            expected = self._check_expr(stmt.target)
        targets = expected_types if expected_types is not None else [expected]
        for target_type in targets:
            if not self._is_expr_assignable(stmt.value, actual, target_type):
                self.errors.append(
                    make_error(
                        "E021",
                        span=stmt.span,
                        found=type_to_string(self._value_type(stmt.value, actual)),
                        expected=type_to_string(target_type),
                    )
                )
        if assignment is not None and len(self.errors) == before:
            self._assigned.add(assignment)
        if destination is not None and instructions is not None:
            instructions[id(stmt)] = AssignValue(
                destination, stmt.value, actual, tuple(targets)
            )

    def _read_type(self, binding: dict) -> Type:
        declared = cast(Type, binding.get("type", AnyType()))
        assignment = binding.get("assignment")
        if assignment is None or assignment in self._assigned:
            return declared
        if not binding.get("is_mut", False):
            return VoidType()
        return unify(declared, VoidType())

    def _check_symbol_stmt(self, stmt: SymbolStmt):
        descriptor = StringType()
        if not self.scope.declare(
            stmt.symbol_name, {"type": descriptor, "is_mut": False, "kind": "symbol"}
        ):
            self.errors.append(
                make_error("E010", span=stmt.span, name=stmt.symbol_name)
            )
        elif self._write_instructions is not None:
            self._write_instructions[id(stmt)] = DeclareSymbol(
                stmt.symbol_name, descriptor
            )

    def _check_import_stmt(self, stmt: ImportStmt):
        from utf.thirsty_lang.package_catalog import PREFIX, is_source_import

        alias = stmt.alias or stmt.module_path
        descriptor: Type = AnyType()
        if stmt.module_path.startswith(PREFIX) and stmt.alias is None:
            self._unsupported(stmt, "Package imports require an explicit alias")
        if self._source_imports is not None and is_source_import(stmt.module_path):
            descriptor = self._source_imports.get(id(stmt), ErrorType())
            if isinstance(descriptor, ErrorType):
                self._unsupported(stmt, "Local source imports must be at module scope")
        elif stmt.module_path == HTTPS_STREAM_MODULE:
            descriptor = ModuleType(
                HTTPS_STREAM_MODULE,
                {"get": FunctionType(
                    [StringType(), StringType(), IntType(), IntType(), IntType()],
                    UnfoldType(BytesType()), required=2,
                )},
            )
        elif stmt.module_path == HTTPS_MODULE:
            descriptor = ModuleType(
                HTTPS_MODULE,
                {
                    "get": FunctionType(
                        [StringType(), StringType(), IntType(), IntType()],
                        DictType(StringType(), AnyType()),
                        required=2,
                    ),
                    "post": FunctionType(
                        [StringType(), StringType(), BytesType(), StringType(), IntType(), IntType()],
                        DictType(StringType(), AnyType()),
                        required=3,
                    ),
                },
            )
        elif stmt.module_path == ASYNC_HTTPS_MODULE:
            response = DictType(StringType(), AnyType())
            https_task = TaskType(response)
            descriptor = ModuleType(
                ASYNC_HTTPS_MODULE,
                {
                    "begin_get": FunctionType(
                        [StringType(), StringType(), IntType(), IntType()], https_task, required=2
                    ),
                    "begin_post": FunctionType(
                        [StringType(), StringType(), BytesType(), StringType(), IntType(), IntType()],
                        https_task,
                        required=3,
                    ),
                    "join": FunctionType([https_task], response),
                    "cancel": FunctionType([https_task], BoolType(), effects=frozenset()),
                },
            )
        elif stmt.module_path == DNS_MODULE:
            descriptor = ModuleType(
                DNS_MODULE,
                {
                    "lookup": FunctionType(
                        [StringType(), IntType()], ReservoirType(StringType()), required=1
                    ),
                },
            )
        elif stmt.module_path == URL_MODULE:
            descriptor = ModuleType(
                URL_MODULE,
                {
                    "parse_http": FunctionType(
                        [StringType()], DictType(StringType(), AnyType()), effects=frozenset()
                    ),
                    "encode_component": FunctionType(
                        [StringType()], StringType(), effects=frozenset()
                    ),
                    "decode_component": FunctionType(
                        [StringType()], StringType(), effects=frozenset()
                    ),
                },
            )
        elif stmt.module_path == TIMEZONE_MODULE:
            descriptor = ModuleType(
                TIMEZONE_MODULE,
                {
                    "format_local": FunctionType(
                        [IntType(), StringType()], StringType(), effects=frozenset()
                    ),
                    "offset_seconds": FunctionType(
                        [IntType(), StringType()], IntType(), effects=frozenset()
                    ),
                    "resolve_local": FunctionType(
                        [StringType(), StringType(), StringType()],
                        IntType(),
                        effects=frozenset(),
                    ),
                },
            )
        elif stmt.module_path == CASING_MODULE:
            descriptor = ModuleType(
                CASING_MODULE,
                {
                    name: FunctionType(
                        [StringType(), StringType()], StringType(), effects=frozenset()
                    )
                    for name in ("lower", "upper")
                },
            )
        elif stmt.module_path == GRAPHEME_MODULE:
            descriptor = ModuleType(
                GRAPHEME_MODULE,
                {
                    name: grapheme_signature(name)
                    for name in ("split", "count", "slice")
                },
            )
        elif stmt.module_path == BINARY_MODULE:
            descriptor = ModuleType(
                BINARY_MODULE,
                {
                    "encode_int": FunctionType(
                        [IntType(), IntType(), StringType(), BoolType()],
                        BytesType(),
                        effects=frozenset(),
                    ),
                    "decode_int": FunctionType(
                        [BytesType(), StringType(), BoolType()],
                        IntType(),
                        effects=frozenset(),
                    ),
                },
            )
        elif stmt.module_path == FILE_LINES_MODULE:
            descriptor = ModuleType(
                FILE_LINES_MODULE,
                {
                    "read": FunctionType(
                        [StringType(), IntType(), IntType()],
                        UnfoldType(StringType()), required=1,
                    ),
                },
            )
        elif stmt.module_path == FILE_CHUNKS_MODULE:
            descriptor = ModuleType(
                FILE_CHUNKS_MODULE,
                {
                    "read": FunctionType(
                        [StringType(), IntType(), IntType()], BytesType()
                    )
                },
            )
        elif stmt.module_path == RANGE_MODULE:
            descriptor = ModuleType(
                RANGE_MODULE,
                {
                    "between": FunctionType(
                        [IntType(), IntType(), IntType()],
                        RangeType(),
                        effects=frozenset(),
                        required=2,
                    )
                },
            )
        elif stmt.module_path == TASK_OPERATIONS_MODULE:
            task = TaskType(AnyType())
            descriptor = ModuleType(
                TASK_OPERATIONS_MODULE,
                {
                    "join": TaskJoinType(),
                    "wait_any": FunctionType(
                        [IntType(), *[task] * MAX_PENDING_TASKS], IntType(), required=2,
                    ),
                    "wait_all": FunctionType(
                        [IntType(), *[task] * MAX_PENDING_TASKS], BoolType(), required=2,
                    ),
                    "ready": FunctionType([task], BoolType()),
                    "cancel": FunctionType([task], BoolType(), effects=frozenset()),
                },
            )
        elif stmt.module_path == ASYNC_DNS_MODULE:
            addresses = TupleType(StringType())
            task = TaskType(addresses)
            descriptor = ModuleType(
                ASYNC_DNS_MODULE,
                {
                    "begin": FunctionType([StringType(), IntType()], task, required=1),
                    "join": FunctionType([task], addresses),
                    "cancel": FunctionType([TaskType(AnyType())], BoolType(), effects=frozenset()),
                },
            )
        elif stmt.module_path == UNFOLD_MODULE:
            descriptor = ModuleType(
                UNFOLD_MODULE,
                {
                    "unfold": FunctionType(
                        [AnyType(), AnyType()], UnfoldType(), effects=frozenset()
                    ),
                    "take": FunctionType(
                        [UnfoldType(), IntType()], UnfoldType(), effects=frozenset()
                    ),
                    "map": FunctionType(
                        [UnfoldType(), AnyType()], UnfoldType(), effects=frozenset()
                    ),
                    "filter": FunctionType(
                        [UnfoldType(), AnyType()], UnfoldType(), effects=frozenset()
                    ),
                },
            )
        if self._effect_instructions is not None:
            self._effect_instructions[id(stmt)] = ImportModule(
                stmt.module_path, alias, descriptor
            )
        binding = {"type": descriptor, "is_mut": False, "kind": "module"}
        if is_source_import(stmt.module_path):
            binding["source_namespace"] = descriptor
        if not self.scope.declare(alias, binding):
            self.errors.append(make_error("E010", span=stmt.span, name=alias))

    def _declare_nominal(
        self, stmt: EnumDecl | StructDecl | InterfaceDecl | ClassDecl
    ) -> EnumType | StructType | InterfaceType | FountainType | None:
        info = self.scope.bindings.get(stmt.name)
        if info is not None:
            descriptor = info.get("type")
            if isinstance(descriptor, (ConstructorType, FountainConstructorType)):
                descriptor = descriptor.instance_type
            if (
                isinstance(
                    descriptor, (EnumType, StructType, InterfaceType, FountainType)
                )
                and descriptor.declaration_id is stmt
            ):
                return descriptor
            return None
        nominal: EnumType | StructType | InterfaceType | FountainType
        if isinstance(stmt, EnumDecl):
            nominal = EnumType(stmt.name, stmt.variants, declaration_id=stmt)
            kind = "enum"
        elif isinstance(stmt, StructDecl):
            nominal = StructType(stmt.name, declaration_id=stmt)
            kind = "struct"
        elif isinstance(stmt, InterfaceDecl):
            nominal = InterfaceType(stmt.name, declaration_id=stmt)
            kind = "interface"
        else:
            nominal = FountainType(stmt.name, stmt)
            kind = "class"
        self.scope.declare(
            stmt.name,
            {
                "type": (
                    FountainConstructorType(nominal)
                    if isinstance(nominal, FountainType)
                    else ConstructorType(nominal)
                ),
                "is_mut": False,
                "kind": kind,
            },
        )
        return nominal

    def _check_enum_decl(self, stmt: EnumDecl):
        if len(stmt.variants) != len(set(stmt.variants)):
            self._unsupported(stmt, f"duplicate variant in enum '{stmt.name}'")
        else:
            # Validate against the reference representation using only
            # literal names and values. Reserved Python metadata must not
            # silently disappear or become a variant on only one backend.
            try:
                representation = Enum(stmt.name, {name: name for name in stmt.variants})  # type: ignore[misc]
                valid = list(representation.__members__) == stmt.variants
            except (TypeError, ValueError):
                valid = False
            if not valid:
                self._unsupported(stmt, f"invalid variant name in enum '{stmt.name}'")
        descriptor = self._declare_nominal(stmt)
        if not isinstance(descriptor, EnumType):
            self.errors.append(make_error("E010", span=stmt.span, name=stmt.name))
            return
        for variant, params in stmt.payloads.items():
            fields = {}
            for name, annotation in params:
                if name in fields:
                    self._unsupported(
                        stmt, f"duplicate field '{name}' in enum variant '{variant}'"
                    )
                fields[name] = (
                    self._resolve_type(annotation, stmt, deferred=True)
                    if annotation
                    else AnyType()
                )
            descriptor.payloads[variant] = fields

    def _check_struct_decl(self, stmt: StructDecl):
        descriptor = self._declare_nominal(stmt)
        if not isinstance(descriptor, StructType):
            self.errors.append(make_error("E010", span=stmt.span, name=stmt.name))
            return
        field_types = {}
        for fname, ftype in stmt.fields:
            if fname in field_types:
                self._unsupported(
                    stmt, f"duplicate field '{fname}' in struct '{stmt.name}'"
                )
            field_types[fname] = (
                self._resolve_type(ftype, stmt, deferred=True) if ftype else AnyType()
            )
        descriptor.field_types.update(field_types)

    def _check_interface_decl(self, stmt: InterfaceDecl):
        descriptor = self._declare_nominal(stmt)
        if not isinstance(descriptor, InterfaceType):
            self.errors.append(make_error("E010", span=stmt.span, name=stmt.name))
            return
        signatures: dict[str, FunctionType] = {}
        if not stmt.methods:
            self._unsupported(stmt, "An interface requires at least one method")
        for name, params, result in stmt.methods:
            names = tuple(parameter for parameter, _ in params)
            if name in signatures:
                self._unsupported(
                    stmt, f"duplicate method '{name}' in interface '{stmt.name}'"
                )
            if len(names) != len(set(names)):
                self._unsupported(
                    stmt, f"duplicate parameter in interface method '{name}'"
                )
            signatures[name] = FunctionType(
                [
                    (
                        self._resolve_type(annotation, stmt, deferred=True)
                        if annotation
                        else AnyType()
                    )
                    for _, annotation in params
                ],
                (
                    self._resolve_type(result, stmt, deferred=True)
                    if result
                    else AnyType()
                ),
                param_names=names,
            )
        descriptor.method_sigs.update(signatures)

    def _check_governed_function_decl(self, stmt: GovernedFunctionDecl):
        # The parser only builds a GovernedFunctionDecl when at least one
        # contract clause (requires / ensures / invariant) is present, so the
        # "missing contract" case is structurally impossible here — no runtime
        # check needed. Type-check the function body like any other.
        self._check_function_decl(stmt)

    def _reject_pending_capture(
        self,
        name: str,
        node: Stmt | Expr,
        *,
        deferred: bool = False,
        provisional: bool = False,
    ) -> bool:
        if not self.scope.pending_capture(name, deferred=deferred):
            return False
        self.errors.append(make_error("E013", span=node.span, name=name))
        return True

    def _check_subscript(self, expr: Subscript) -> Type:
        receiver_type, index_type, targets = self._subscript_targets(
            expr, assignment=False
        )
        slot = self._literal_slot(expr)
        result = self._check_expr(slot) if slot is not None else _join_types(targets)
        if self._expression_instructions is not None:
            self._expression_instructions[id(expr)] = IndexInstruction(
                expr.obj, expr.index, receiver_type, index_type, result
            )
        return result

    def _subscript_targets(
        self, expr: Subscript, *, assignment: bool
    ) -> tuple[Type, Type, list[Type]]:
        collection_type = self._check_expr(expr.obj)
        index_type = self._check_expr(expr.index)
        targets = [
            self._subscript_type(item, index_type, expr, assignment=assignment)
            for item in _alternatives(collection_type)
        ]
        return collection_type, index_type, targets

    def _subscript_type(
        self,
        collection_type: Type,
        index_type: Type,
        expr: Subscript,
        *,
        assignment: bool,
    ) -> Type:
        if isinstance(collection_type, ModuleType) and not assignment:
            if not isinstance(index_type, (StringType, AnyType, ErrorType)):
                self._unsupported(expr.index, "Module export name must be a String")
                return ErrorType()
            if isinstance(expr.index, StringLiteral):
                member = MemberAccess(expr.span, expr.obj, expr.index.value)
                factory = self._fountain_constructor_reference(member)
                if factory is not None:
                    self._factory_reads[id(expr)] = factory
                return self._check_member_type(collection_type, member)
            return AnyType()
        if isinstance(collection_type, QuenchedType):
            if not isinstance(index_type, (StringType, AnyType, ErrorType)):
                self._unsupported(expr.index, "Quenched indices must be Strings")
                return ErrorType()
            if isinstance(expr.index, StringLiteral):
                return self._quenched_field(collection_type, expr.index.value, expr)
            if assignment:
                # The runtime distinguishes the metadata and payload keys.
                return AnyType()
            return _join_types([StringType(), collection_type.inner_type, VoidType()])
        if isinstance(collection_type, DictType):
            if not self._is_expr_assignable(
                expr.index, index_type, collection_type.key_type
            ):
                self.errors.append(
                    make_error(
                        "E021",
                        span=expr.index.span,
                        found=type_to_string(self._value_type(expr.index, index_type)),
                        expected=type_to_string(collection_type.key_type),
                    )
                )
            return collection_type.value_type
        if isinstance(
            collection_type,
            (ReservoirType, StringType, BytesType, TupleType, RangeType),
        ):
            if not isinstance(index_type, (IntType, AnyType, ErrorType)):
                self._unsupported(expr.index, "Sequence index must be an Int")
            if isinstance(collection_type, ReservoirType):
                return collection_type.inner_type
            if assignment:
                self._unsupported(expr, f"{collection_type} indices cannot be assigned")
            if isinstance(collection_type, (BytesType, RangeType)):
                return IntType()
            if isinstance(collection_type, TupleType):
                if isinstance(collection_type, PositionalTupleType):
                    index = _literal_integer(expr.index)
                    if index is not None:
                        try:
                            return collection_type.type_args[index]
                        except IndexError:
                            self._unsupported(
                                expr.index, "Index is outside the positional tuple"
                            )
                            return ErrorType()
                return collection_type.item_type
            return StringType()
        if isinstance(collection_type, (AnyType, ErrorType)):
            return collection_type
        self._unsupported(expr.obj, "Indexing requires a sequence or dictionary")
        return ErrorType()

    def _stable_source_namespace(self, expr: Identifier) -> ModuleType | AnyType | None:
        if self.scope.pending_capture(expr.name):
            return None
        binding = self.scope.lookup(expr.name)
        if binding is None or binding.get("is_mut"):
            return None
        descriptor = binding.get("source_namespace")
        return descriptor if isinstance(descriptor, (ModuleType, AnyType)) else None

    def _fountain_constructor_reference(
        self, expr: Expr
    ) -> FountainConstructorType | None:
        """Track constructor identity only through stable names and exports."""
        if isinstance(expr, MemberAccess) and isinstance(expr.obj, Identifier):
            namespace = self._stable_source_namespace(expr.obj)
            descriptor = (
                namespace.exports.get(expr.member)
                if isinstance(namespace, ModuleType)
                else None
            )
        elif isinstance(expr, Identifier) and not self.scope.pending_capture(expr.name):
            binding = self.scope.lookup(expr.name)
            descriptor = (
                binding.get("type") if binding and not binding.get("is_mut") else None
            )
        else:
            return None
        return descriptor if isinstance(descriptor, FountainConstructorType) else None

    def _check_extrema_call(
        self, name: str, expr: CallExpr, argument_types: list[Type]
    ) -> Type:
        """Preserve the winning argument's type, including mutable aliases."""
        if not argument_types or (name == "abs" and len(argument_types) != 1):
            self.errors.append(
                make_error(
                    "E030",
                    span=expr.span,
                    name=name,
                    expected=1 if name == "abs" else "at least 1",
                    got=len(argument_types),
                )
            )
            return ErrorType()
        if expr.arg_names:
            self._unsupported(expr, f"{name} requires positional arguments")
            return ErrorType()
        if name == "abs":
            for item in _alternatives(argument_types[0]):
                if not isinstance(
                    item, (IntType, FloatType, DecimalType, AnyType, ErrorType)
                ):
                    self._unsupported(
                        expr.args[0], "abs requires Int, Float or Decimal"
                    )
                    return ErrorType()
            return argument_types[0]
        if len(argument_types) == 1:
            return argument_types[0]

        # Only Int and Float share an ordering across different scalar kinds.
        family = None
        for argument, supplied in zip(expr.args, argument_types, strict=True):
            for item in _alternatives(supplied):
                if isinstance(item, (AnyType, ErrorType)):
                    continue
                if isinstance(item, (IntType, FloatType)):
                    kind: type[Type] | None = IntType
                elif isinstance(item, TupleType):
                    kind = TupleType
                elif isinstance(
                    item, (DecimalType, StringType, ReservoirType, BytesType)
                ):
                    kind = type(item)
                else:
                    kind = None
                if kind is None or (family is not None and family != kind):
                    self._unsupported(
                        argument, f"{name} requires mutually ordered arguments"
                    )
                    return ErrorType()
                family = kind

        if any(isinstance(item, AnyType) for item in argument_types):
            return AnyType()
        result = ValueChoiceType(tuple(argument_types))
        return result.alternatives[0] if len(result.alternatives) == 1 else result

    def _check_collection_call(
        self, name: str, expr: CallExpr, argument_types: list[Type]
    ) -> Type:
        """Check direct builtin calls without visiting arguments twice."""

        minimum = 2 if name == "get" else 1
        maximum = 1 if name == "pop" else 2
        if not minimum <= len(argument_types) <= maximum:
            self.errors.append(
                make_error(
                    "E030",
                    span=expr.span,
                    name=name,
                    expected=minimum if minimum == maximum else "1 to 2",
                    got=len(expr.args),
                )
            )
            return ErrorType()
        if expr.arg_names:
            self._unsupported(expr, f"{name} requires positional arguments")
            return ErrorType()
        if name == "split":
            for position, supplied in enumerate(argument_types):
                for item in _alternatives(supplied):
                    if isinstance(item, (StringType, AnyType, ErrorType)):
                        continue
                    if position == 1 and isinstance(item, VoidType):
                        continue
                    expected = "String or none" if position else "String"
                    self._unsupported(expr.args[position], f"split requires {expected}")
            return ReservoirType(StringType())

        receivers = _alternatives(argument_types[0])
        if name == "pop":
            results: list[Type] = []
            for receiver in receivers:
                if isinstance(receiver, ReservoirType):
                    results.append(unify(receiver.inner_type, VoidType()))
                elif isinstance(receiver, (AnyType, ErrorType)):
                    results.append(receiver)
                else:
                    self._unsupported(expr.args[0], "pop requires a reservoir")
                    results.append(ErrorType())
            return _join_types(results)

        access = Subscript(expr.span, *expr.args)
        targets = [
            self._subscript_type(item, argument_types[1], access, assignment=False)
            for item in receivers
        ]
        slot = self._literal_slot(access)
        return self._check_expr(slot) if slot is not None else _join_types(targets)

    def _check_invocation(
        self,
        expr: CallExpr | NewExpr,
        callee: Expr | str,
        callee_type: Type,
        argument_types: list[Type],
    ) -> Type:
        if (
            isinstance(expr, CallExpr)
            and isinstance(callee, Identifier)
            and callee.name in ("get", "pop", "split", "abs", "min", "max")
            and (binding := self.scope.lookup(callee.name)) is not None
            and binding.get("kind") == "builtin"
        ):
            if callee.name in ("abs", "min", "max"):
                result = self._check_extrema_call(callee.name, expr, argument_types)
            else:
                result = self._check_collection_call(callee.name, expr, argument_types)
        else:
            result = self._check_call_signature(
                callee_type, expr.args, argument_types, expr, callee
            )
        if self._invocation_instructions is not None:
            self._invocation_instructions[id(expr)] = CallInstruction(
                callee,
                callee_type,
                tuple(expr.args),
                tuple(argument_types),
                expr.arg_names,
                result,
            )
        return result

    def _check_invoked_lambda(
        self, callee: LambdaExpr, arg_types: list[Type], names: tuple[str, ...] = ()
    ) -> FunctionType:
        if isinstance(callee, GeneratorExpr) or all(
            annotation is not None for _, annotation in callee.params
        ):
            return self._check_lambda(callee)
        parameters = tuple(name for name, _ in callee.params)
        required = len(parameters) - len(callee.defaults)
        try:
            slots = argument_order(parameters, len(arg_types), names, required)
        except TypeError:
            # The shared invocation checker reports arity and argument names.
            return self._check_lambda(callee)
        supplied_types = tuple(
            arg_types[source] if source is not None else None for source in slots
        )
        return self._check_lambda(callee, supplied_types=supplied_types)

    def _check_pipeline_invocation(self, expr: PipeExpr | PipelineExpr) -> Type:
        value_type = self._check_expr(expr.left)
        stage_type = (
            self._check_invoked_lambda(expr.right, [value_type])
            if isinstance(expr.right, LambdaExpr)
            else self._check_expr(expr.right)
        )
        if isinstance(stage_type, AnyType):
            stage_type = self._fountain_constructor_reference(expr.right) or stage_type
        return_input = isinstance(expr, PipeExpr)
        alternatives = []
        for stage in _alternatives(stage_type):
            if isinstance(
                stage,
                (
                    FunctionType,
                    ConstructorType,
                    FunctionUnionType,
                    FountainConstructorType,
                ),
            ):
                result = self._check_call_signature(
                    stage, [expr.left], [value_type], expr, expr.right
                )
            elif return_input and isinstance(stage, AnyType):
                result = AnyType()
            else:
                result = value_type if return_input else stage
            alternatives.append(result)
        result = _join_types(alternatives)
        if self._invocation_instructions is not None:
            self._invocation_instructions[id(expr)] = PipelineInstruction(
                expr.left, value_type, expr.right, stage_type, return_input, result
            )
        return result

    def _check_call_signature(self, callee_type, args, arg_types, call, callee) -> Type:
        """Validate one invocation against every possible known callable."""
        if isinstance(callee_type, ValueChoiceType):
            return _join_types(
                [
                    self._check_call_signature(item, args, arg_types, call, callee)
                    for item in callee_type.alternatives
                ]
            )
        signatures: tuple[FunctionType, ...]
        if isinstance(callee_type, FunctionType):
            signatures = (callee_type,)
        elif isinstance(callee_type, ConstructorType):
            signatures = (callee_type.signature,)
        elif isinstance(callee_type, FunctionUnionType):
            signatures = tuple(
                item.signature if isinstance(item, ConstructorType) else item
                for item in callee_type.alternatives
            )
        elif isinstance(callee_type, FountainConstructorType):
            if callee_type.signature is None:
                return callee_type.instance_type
            signatures = (callee_type.signature,)
        elif isinstance(callee_type, AnyType):
            return AnyType()
        elif isinstance(callee_type, ErrorType):
            return callee_type
        else:
            self.errors.append(
                make_error("E031", span=call.span, found=type_to_string(callee_type))
            )
            return ErrorType()
        def return_type(signature: FunctionType) -> Type:
            if isinstance(signature, TaskJoinType) and len(arg_types) == 1:
                return _join_types([
                    item.type_args[0] if isinstance(item, TaskType) else AnyType()
                    for item in _alternatives(arg_types[0])
                ])
            return signature.return_type

        result = return_type(signatures[0])
        names = call.arg_names if isinstance(call, (CallExpr, NewExpr)) else ()
        reported_arity = set()
        for signature in signatures:
            result = unify(result, return_type(signature))
            minimum, maximum = signature.minimum_arity, len(signature.param_types)
            if not minimum <= len(args) <= maximum:
                bounds = (minimum, maximum)
                if bounds not in reported_arity:
                    self.errors.append(
                        make_error(
                            "E030",
                            span=call.span,
                            name=_callee_label(callee),
                            expected=(
                                maximum
                                if minimum == maximum
                                else f"{minimum} to {maximum}"
                            ),
                            got=len(args),
                        )
                    )
                    reported_arity.add(bounds)
                continue
            bindings: Iterable[tuple[Expr, Type, Type]]
            if names:
                try:
                    order = argument_order(
                        signature.param_names, len(args), names, minimum
                    )
                except TypeError as error:
                    self._unsupported(call, str(error))
                    continue
                bindings = (
                    (args[source], arg_types[source], signature.param_types[slot])
                    for slot, source in enumerate(order)
                    if source is not None
                )
            else:
                bindings = zip(args, arg_types, signature.param_types, strict=False)
            for arg, actual, expected_type in bindings:
                if not self._is_expr_assignable(arg, actual, expected_type):
                    self.errors.append(
                        make_error(
                            "E021",
                            span=arg.span,
                            found=type_to_string(self._value_type(arg, actual)),
                            expected=type_to_string(expected_type),
                        )
                    )
        return result

    def _quenched_field(self, descriptor: QuenchedType, name: str, expr: Expr) -> Type:
        if name == "type":
            return StringType()
        if name == "value":
            return unify(descriptor.inner_type, VoidType())
        self._unsupported(expr, f"Quenched has no field '{name}'")
        return ErrorType()

    def _check_member_type(
        self,
        object_type: Type,
        expr: MemberAccess,
        *,
        assignment: bool = False,
        result_ok: bool | None = None,
    ) -> Type:
        """Member access respects constructor/instance identity through choices."""
        if isinstance(object_type, (AnyType, FountainType)):
            return AnyType()
        if isinstance(object_type, ModuleType):
            member_type = object_type.exports.get(expr.member)
            if member_type is not None and not assignment:
                if isinstance(member_type, FountainConstructorType):
                    return AnyType()
                return member_type
            self._unsupported(
                expr, f"Cannot assign or access module export '{expr.member}'"
            )
            return ErrorType()
        if isinstance(object_type, RangeType):
            if not assignment and expr.member in ("start", "stop", "step", "length"):
                return IntType()
            self._unsupported(
                expr,
                (
                    f"Range has no writable member '{expr.member}'"
                    if assignment
                    else f"Range has no field '{expr.member}'"
                ),
            )
            return ErrorType()
        if isinstance(object_type, UnfoldType):
            self._unsupported(expr, "Unfold has no exposed members")
            return ErrorType()
        if isinstance(object_type, ResultType):
            if assignment:
                self._unsupported(expr, "Result fields are read-only")
                return ErrorType()
            if expr.member in ("is_ok", "is_err"):
                return BoolType()
            if expr.member == "value":
                if result_ok is not None:
                    return object_type.ok_type if result_ok else VoidType()
                return unify(object_type.ok_type, VoidType())
            if expr.member == "error":
                if result_ok is not None:
                    return VoidType() if result_ok else object_type.err_type
                return unify(object_type.err_type, VoidType())
            if expr.member == "unwrap":
                return FunctionType([], object_type.ok_type)
            if expr.member == "unwrap_error":
                return FunctionType([], object_type.err_type)
            self._unsupported(expr, f"Result has no field '{expr.member}'")
            return ErrorType()
        if isinstance(object_type, QuenchedType):
            return self._quenched_field(object_type, expr.member, expr)
        if isinstance(object_type, DictType):
            if not is_assignable(StringType(), object_type.key_type):
                self._unsupported(
                    expr, "Dictionary member access requires a String key"
                )
            # Native dictionary members use .get(), so absence yields none.
            return (
                object_type.value_type
                if assignment
                else unify(object_type.value_type, VoidType())
            )
        if isinstance(object_type, ErrorType):
            return object_type
        if isinstance(object_type, (FunctionUnionType, ValueChoiceType)):
            members = [
                self._check_member_type(
                    item, expr, assignment=assignment, result_ok=result_ok
                )
                for item in object_type.alternatives
            ]
            if any(isinstance(item, ErrorType) for item in members):
                return ErrorType()
            result = members[0]
            for member in members[1:]:
                result = unify(result, member)
            return result
        if isinstance(object_type, ConstructorType):
            instance_type = object_type.instance_type
            if isinstance(instance_type, EnumType):
                if expr.member in instance_type.variants:
                    fields = instance_type.payloads.get(expr.member)
                    if fields:
                        return FunctionType(
                            list(fields.values()),
                            instance_type,
                            param_names=tuple(fields),
                        )
                    return instance_type
                self._unsupported(
                    expr, f"'{instance_type.name}' has no variant '{expr.member}'"
                )
            elif isinstance(instance_type, InterfaceType):
                self._unsupported(expr, "Interface methods require an implementation")
            else:
                self._unsupported(expr, "Struct fields require an instance")
        elif isinstance(object_type, InterfaceType):
            signature = object_type.method_sigs.get(expr.member)
            if signature is not None and not assignment:
                return signature
            if assignment:
                self._unsupported(expr, "Interface methods are read-only")
            else:
                self._unsupported(
                    expr, f"'{object_type.name}' has no method '{expr.member}'"
                )
        elif isinstance(object_type, StructType):
            if expr.member in object_type.field_types:
                return object_type.field_types[expr.member]
            self._unsupported(
                expr, f"'{object_type.name}' has no field '{expr.member}'"
            )
        elif isinstance(object_type, EnumType):
            self._unsupported(expr, "Enum variant access requires a constructor")
        else:
            self._unsupported(
                expr, f"Type {type_to_string(object_type)} does not expose members"
            )
        return ErrorType()

    def _check_binary_types(
        self, expr: BinaryOp, left_type: Type, right_type: Type
    ) -> Type:
        if expr.op in (TokenType.EQEQ, TokenType.NE) and any(
            isinstance(operand, VoidType) for operand in (left_type, right_type)
        ):
            return BoolType()
        numeric_operands = isinstance(left_type, (IntType, FloatType)) and isinstance(
            right_type, (IntType, FloatType)
        )
        boolean_operand = isinstance(left_type, BoolType) or isinstance(
            right_type, BoolType
        )
        if boolean_operand and expr.op not in (TokenType.AND, TokenType.OR):
            boolean_equality = expr.op in (TokenType.EQEQ, TokenType.NE) and all(
                isinstance(operand, (BoolType, AnyType, ErrorType))
                for operand in (left_type, right_type)
            )
            if not boolean_equality:
                self._unsupported(
                    expr,
                    "Bool operands support only Boolean equality and logical operators",
                )
                return ErrorType()
        if expr.op == TokenType.SLASH and any(
            isinstance(operand, DecimalType) for operand in (left_type, right_type)
        ):
            self._unsupported(
                expr, "Use decimal.divide with an explicit scale and rounding mode"
            )
            return ErrorType()
        if (
            isinstance(left_type, SetType) or isinstance(right_type, SetType)
        ) and expr.op not in (TokenType.EQEQ, TokenType.NE):
            self._unsupported(expr, "Set supports equality and inequality only")
            return ErrorType()
        # Comparison ops return Bool
        if expr.op in (
            TokenType.EQEQ,
            TokenType.NE,
            TokenType.LT,
            TokenType.GT,
            TokenType.LE,
            TokenType.GE,
        ):
            if (
                not isinstance(left_type, type(right_type))
                and not numeric_operands
                and not isinstance(left_type, AnyType)
                and not isinstance(right_type, AnyType)
            ):
                self.errors.append(
                    make_error(
                        "E022",
                        span=expr.span,
                        op=expr.op.name,
                        expected=type_to_string(left_type),
                        found=type_to_string(right_type),
                    )
                )
            return BoolType()
        if expr.op == TokenType.STAR:
            for sequence, count, count_expr in (
                (left_type, right_type, expr.right),
                (right_type, left_type, expr.left),
            ):
                if isinstance(
                    sequence, (StringType, ReservoirType, BytesType, TupleType)
                ):
                    if isinstance(count, (IntType, AnyType)):
                        if isinstance(sequence, PositionalTupleType):
                            times = _literal_integer(count_expr)
                            if (
                                times is not None
                                and max(0, times) * len(sequence.type_args)
                                <= MAX_POSITIONAL_TUPLE_ITEMS
                            ):
                                return _tuple_shape(sequence.type_args * max(0, times))
                            return TupleType(sequence.item_type)
                        return sequence
                    if not isinstance(count, ErrorType):
                        self.errors.append(
                            make_error(
                                "E022",
                                span=expr.span,
                                op=expr.op.name,
                                expected="Int",
                                found=type_to_string(count),
                            )
                        )
                    return ErrorType()
        if isinstance(left_type, TupleType) or isinstance(right_type, TupleType):
            if expr.op == TokenType.PLUS and all(
                isinstance(operand, (TupleType, AnyType))
                for operand in (left_type, right_type)
            ):
                if isinstance(left_type, PositionalTupleType) and isinstance(
                    right_type, PositionalTupleType
                ):
                    return _tuple_shape(left_type.type_args + right_type.type_args)
                left_item = (
                    left_type.item_type
                    if isinstance(left_type, TupleType)
                    else left_type
                )
                right_item = (
                    right_type.item_type
                    if isinstance(right_type, TupleType)
                    else right_type
                )
                return TupleType(unify(left_item, right_item))
            if not isinstance(left_type, ErrorType) and not isinstance(
                right_type, ErrorType
            ):
                self._unsupported(
                    expr, "Tuple supports concatenation, repetition, and comparison"
                )
            return ErrorType()
        if isinstance(left_type, BytesType) or isinstance(right_type, BytesType):
            if expr.op == TokenType.PLUS and all(
                isinstance(operand, (BytesType, AnyType))
                for operand in (left_type, right_type)
            ):
                return BytesType()
            if not isinstance(left_type, ErrorType) and not isinstance(
                right_type, ErrorType
            ):
                self._unsupported(
                    expr, "Bytes support concatenation, repetition, and comparison"
                )
            return ErrorType()
        if isinstance(left_type, DecimalType) and isinstance(
            right_type, (DecimalType, AnyType)
        ):
            return DecimalType()
        if isinstance(right_type, DecimalType) and isinstance(left_type, AnyType):
            return DecimalType()
        # Concatenation allocates fresh outer slots; nested references stay shared.
        if (
            expr.op == TokenType.PLUS
            and isinstance(left_type, ReservoirType)
            and isinstance(right_type, ReservoirType)
        ):
            return ReservoirType(unify(left_type.inner_type, right_type.inner_type))
        # Arithmetic ops
        if (
            not is_assignable(right_type, left_type)
            and not numeric_operands
            and not isinstance(left_type, AnyType)
            and not isinstance(right_type, AnyType)
        ):
            self.errors.append(
                make_error(
                    "E022",
                    span=expr.span,
                    op=expr.op.name,
                    expected=type_to_string(left_type),
                    found=type_to_string(right_type),
                )
            )
        if expr.op == TokenType.SLASH and numeric_operands:
            return FloatType()
        if isinstance(left_type, FloatType) or isinstance(right_type, FloatType):
            return FloatType()
        return left_type

    def _check_expr(self, expr: Expr) -> Type:
        """Type-check an expression and return its Type."""
        if isinstance(expr, IntLiteral):
            return IntType()
        elif isinstance(expr, FloatLiteral):
            return FloatType()
        elif isinstance(expr, StringLiteral):
            return StringType()
        elif isinstance(expr, BoolLiteral):
            return BoolType()
        elif isinstance(expr, NoneLiteral):
            return VoidType()
        elif isinstance(expr, ErrorLiteral):
            return ErrorType()
        elif isinstance(expr, QuenchedLiteral):
            optional_value_type = (
                self._check_expr(expr.value) if expr.value is not None else None
            )
            inner = (
                self._resolve_type(expr.type_param, expr)
                if expr.type_param
                else AnyType()
            )
            quenched_type = QuenchedType(inner)
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = QuenchedLiteralInstruction(
                    expr.type_param, expr.value, optional_value_type, quenched_type
                )
            return quenched_type
        elif isinstance(expr, ResultLiteral):
            payload_type = self._check_expr(expr.value)
            result_literal_type = (
                ResultType(payload_type, AnyType())
                if expr.is_ok
                else ResultType(AnyType(), payload_type)
            )
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = ResultLiteralInstruction(
                    expr.is_ok, expr.value, result_literal_type
                )
            return result_literal_type
        elif isinstance(expr, AssignStmt):
            self.errors.append(
                Diagnostic(
                    "E901",
                    "Assignment cannot be used as an expression",
                    expr.span,
                    "error",
                )
            )
            return ErrorType()
        elif isinstance(expr, Identifier):
            if expr.name == "__error__":
                return ErrorType()
            # `this` is bound at runtime inside fountain methods; its members are
            # resolved dynamically, so treat the receiver as Any rather than
            # flagging it as an unknown identifier.
            if expr.name == "this":
                return AnyType()
            if self._reject_pending_capture(expr.name, expr):
                return ErrorType()
            info = self.scope.lookup(expr.name)
            if info is None:
                suggestions: list[str] = []
                s: Scope | None = self.scope
                while s:
                    suggestions.extend(s.bindings.keys())
                    s = s.parent
                matches = _nearest_match(expr.name, list(set(suggestions)))
                msg = f"Unknown identifier: '{expr.name}'"
                if matches:
                    msg += f" Did you mean: {', '.join(matches)}?"
                self.errors.append(Diagnostic("E011", msg, expr.span, "error"))
                return ErrorType()
            descriptor = self._read_type(info)
            if isinstance(descriptor, FountainConstructorType):
                if not info.get("is_mut"):
                    self._factory_reads[id(expr)] = descriptor
                return AnyType()
            return descriptor
        elif isinstance(expr, TypeTest):
            tested_type = self._check_expr(expr.value)
            before = len(self.errors)
            target = self._resolve_type(expr.annotation, expr)
            diagnosed = len(self.errors) != before
            if self._expression_instructions is not None:
                resolved_target = target if not diagnosed else None
                if diagnosed and self._resolved_annotations is not None:
                    # A type alias can erase a diagnosed argument and still
                    # yield a descriptor needed by runtime-only predicates.
                    resolved_target = self._resolved_annotations.get(
                        (id(expr), expr.annotation)
                    )
                if resolved_target is not None:
                    self._expression_instructions[id(expr)] = TypeTestInstruction(
                        expr.value, tested_type, expr.annotation, resolved_target
                    )
            if diagnosed:
                return ErrorType()
            if not isinstance(target, TYPE_TEST_TARGETS):
                self.errors.append(
                    make_error(
                        "E026",
                        span=expr.span,
                        detail=f"Type test requires a scalar or a declared nominal type, got {target}",
                    )
                )
                return ErrorType()
            declaration = (
                target.declaration_id
                if isinstance(
                    target, (EnumType, InterfaceType, StructType, FountainType)
                )
                else None
            )
            self._type_guards[id(expr)] = TypeGuard(
                (type(target), id(declaration)), target
            )
            return BoolType()
        elif isinstance(expr, BinaryOp):
            left_type = self._check_expr(expr.left)
            if expr.op in (TokenType.AND, TokenType.OR):
                yes, no = self._guard_facts(expr.left)
                with self._under_guard(yes if expr.op == TokenType.AND else no):
                    right_type = self._check_expr(expr.right)
                binary_result = unify(left_type, right_type)
            else:
                right_type = self._check_expr(expr.right)
                binary_result = _join_types(
                    [
                        self._check_binary_types(expr, left, right)
                        for left in _alternatives(left_type)
                        for right in _alternatives(right_type)
                    ]
                )
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = BinaryInstruction(
                    expr.op, expr.left, expr.right, left_type, right_type, binary_result
                )
            return binary_result
        elif isinstance(expr, LambdaExpr):
            return self._check_lambda(expr)
        elif isinstance(expr, UnaryOp):
            operand_type = self._check_expr(expr.operand)
            unary_result = operand_type
            if expr.op == TokenType.NOT:
                unary_result = BoolType()
            elif expr.op == TokenType.MINUS and not all(
                isinstance(item, (IntType, FloatType, DecimalType, AnyType, ErrorType))
                for item in _alternatives(operand_type)
            ):
                self._unsupported(
                    expr, "Arithmetic negation requires Int, Float, or Decimal"
                )
                unary_result = ErrorType()
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = UnaryInstruction(
                    expr.op, expr.operand, operand_type, unary_result
                )
            return unary_result
        elif isinstance(expr, CallExpr):
            # E053: a governed function may not be called from core mode.
            if (
                isinstance(expr.callee, Identifier)
                and expr.callee.name in self._governed_names
                and not self.in_governed_mode
            ):
                self.errors.append(
                    make_error("E053", span=expr.span, name=expr.callee.name)
                )
            callee_type: Type
            if isinstance(expr.callee, LambdaExpr):
                arg_types = [self._check_expr(arg) for arg in expr.args]
                callee_type = self._check_invoked_lambda(
                    expr.callee, arg_types, expr.arg_names
                )
            else:
                callee_type = self._check_expr(expr.callee)
                if isinstance(callee_type, AnyType):
                    callee_type = (
                        self._fountain_constructor_reference(expr.callee) or callee_type
                    )
                arg_types = [self._check_expr(arg) for arg in expr.args]
            return self._check_invocation(expr, expr.callee, callee_type, arg_types)
        elif isinstance(expr, (PipeExpr, PipelineExpr)):
            return self._check_pipeline_invocation(expr)
        elif isinstance(expr, GuardExpr):
            condition_type = self._check_condition(expr.condition)
            yes, _ = self._guard_facts(expr.condition)
            with self._isolated_assignments(), self._under_guard(yes):
                value_type = self._check_expr(expr.expr)
            if isinstance(expr.condition, BoolLiteral):
                guard_result = value_type if expr.condition.value else VoidType()
            else:
                guard_result = unify(value_type, VoidType())
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = GuardExpressionInstruction(
                    expr.condition, condition_type, expr.expr, value_type, guard_result
                )
            return guard_result
        elif isinstance(expr, FloodExpr):
            flood_target = self._check_expr(expr.target)
            flooded = _join_types(
                [
                    item if isinstance(item, ReservoirType) else ReservoirType(item)
                    for item in _alternatives(flood_target)
                ]
            )
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = FloodInstruction(
                    expr.target, flood_target, flooded
                )
            return flooded
        elif isinstance(expr, DripExpr):
            drip_target = self._check_expr(expr.target)
            dripped = _join_types(
                [
                    (
                        unify(item.inner_type, VoidType())
                        if isinstance(item, ReservoirType)
                        else item if isinstance(item, AnyType) else VoidType()
                    )
                    for item in _alternatives(drip_target)
                ]
            )
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = DripInstruction(
                    expr.target, drip_target, dripped
                )
            return dripped
        elif isinstance(expr, EvaporateExpr):
            clear_target = self._check_expr(expr.target)
            cleared = VoidType()
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = EvaporateInstruction(
                    expr.target, clear_target, cleared
                )
            return cleared
        elif isinstance(expr, CondenseExpr):
            condense_target_type = self._check_expr(expr.target)
            outcomes: list[Type] = []
            for item in _alternatives(condense_target_type):
                if isinstance(item, QuenchedType):
                    outcomes.append(unify(item.inner_type, VoidType()))
                elif isinstance(item, DictType):
                    outcomes.append(unify(item.value_type, VoidType()))
                else:
                    outcomes.append(item if isinstance(item, AnyType) else VoidType())
            condensed_type = _join_types(outcomes)
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = CondenseInstruction(
                    expr.target, condense_target_type, condensed_type
                )
            return condensed_type
        elif isinstance(expr, ArrayLiteral):
            element_types = [self._check_expr(element) for element in expr.elements]
            elem = element_types[0] if element_types else AnyType()
            for element_type in element_types[1:]:
                elem = unify(elem, element_type)
            reservoir_literal_type = ReservoirType(elem)
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = ReservoirLiteralInstruction(
                    tuple(expr.elements), tuple(element_types), reservoir_literal_type
                )
            return reservoir_literal_type
        elif isinstance(
            expr, (ReservoirComprehension, SetComprehension, DictComprehension)
        ):
            return self._check_comprehension(expr)
        elif isinstance(expr, DictLiteral):
            key_types = []
            value_types = []
            literal_keys: set = set()
            for key, value in expr.items:
                key_types.append(self._check_expr(key))
                value_types.append(self._check_expr(value))
                if isinstance(
                    key,
                    (IntLiteral, FloatLiteral, StringLiteral, BoolLiteral, NoneLiteral),
                ):
                    literal_value = None if isinstance(key, NoneLiteral) else key.value
                    if literal_value in literal_keys:
                        self._unsupported(
                            key, f"duplicate dictionary key: {literal_value!r}"
                        )
                    literal_keys.add(literal_value)
            key_type = key_types[0] if key_types else AnyType()
            value_type = value_types[0] if value_types else AnyType()
            for next_type in key_types[1:]:
                key_type = unify(key_type, next_type)
            for next_type in value_types[1:]:
                value_type = unify(value_type, next_type)
            dict_literal_type = DictType(key_type, value_type)
            if self._expression_instructions is not None:
                entries = tuple(
                    DictLiteralEntry(key, value, checked_key_type, checked_value_type)
                    for (key, value), checked_key_type, checked_value_type in zip(
                        expr.items, key_types, value_types, strict=True
                    )
                )
                self._expression_instructions[id(expr)] = DictLiteralInstruction(
                    entries, dict_literal_type
                )
            return dict_literal_type
        elif isinstance(expr, MemberAccess):
            object_type = self._check_expr(expr.obj)
            binding = (
                self.scope.lookup(expr.obj.name)
                if isinstance(expr.obj, Identifier)
                else None
            )
            member_type = self._check_member_type(
                object_type,
                expr,
                result_ok=binding.get("result_ok") if binding else None,
            )
            if isinstance(member_type, AnyType):
                factory = self._fountain_constructor_reference(expr)
                if factory is not None:
                    self._factory_reads[id(expr)] = factory
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = MemberInstruction(
                    expr.obj, expr.member, object_type, member_type
                )
            return member_type
        elif isinstance(expr, Subscript):
            return self._check_subscript(expr)
        elif isinstance(expr, SliceExpr):
            collection_type = self._check_expr(expr.obj)
            bounds = (expr.start, expr.stop, expr.step)
            bound_types: list[Type | None] = []
            for bound in bounds:
                bound_type = None
                if bound is not None:
                    bound_type = self._check_expr(bound)
                    if not isinstance(
                        bound_type, (IntType, VoidType, AnyType, ErrorType)
                    ):
                        self._unsupported(bound, "Slice bound must be an Int or none")
                bound_types.append(bound_type)
            slice_type: Type = collection_type
            if not all(
                isinstance(
                    item,
                    (
                        ReservoirType,
                        StringType,
                        BytesType,
                        TupleType,
                        RangeType,
                        AnyType,
                        ErrorType,
                    ),
                )
                for item in _alternatives(collection_type)
            ):
                self._unsupported(
                    expr.obj,
                    "Slicing requires a sequence (list, string, tuple, bytes, or Range)",
                )
                slice_type = ErrorType()
            elif any(
                isinstance(item, PositionalTupleType)
                for item in _alternatives(collection_type)
            ):
                slice_type = _join_types(
                    [
                        (
                            _slice_tuple_shape(item, bounds)
                            if isinstance(item, PositionalTupleType)
                            else item
                        )
                        for item in _alternatives(collection_type)
                    ]
                )
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = SliceInstruction(
                    expr.obj, bounds, collection_type, tuple(bound_types), slice_type
                )
            return slice_type
        elif isinstance(expr, SanitizeExpr):
            self._unsupported(
                expr, "sanitize requires an explicit validator or encoding"
            )
            return self._check_expr(expr.expr)
        elif isinstance(expr, ArmorExpr):
            self._unsupported(expr, "armor has no protection implementation")
            return self._check_expr(expr.expr)
        elif isinstance(expr, NewExpr):
            argument_types = [self._check_expr(arg) for arg in expr.args]
            pending = self._reject_pending_capture(expr.class_name, expr)
            info = None if pending else self.scope.lookup(expr.class_name)
            if info is None and not pending:
                self.errors.append(
                    make_error("E011", span=expr.span, name=expr.class_name)
                )
            # The ordinary diagnostics above still reject an invalid use.
            # Predicate facts must also represent unreachable error-typed operands.
            callee_type = (
                info.get("type", AnyType()) if info is not None else ErrorType()
            )
            if (
                isinstance(callee_type, FountainConstructorType)
                and info is not None
                and info.get("is_mut")
            ):
                callee_type = AnyType()
            return self._check_invocation(
                expr, expr.class_name, callee_type, argument_types
            )
        elif isinstance(expr, CascadeCall):
            # Cascade waits for completion and yields the expression's value.
            return self._check_expr(expr.expr)
        elif isinstance(expr, SymbolExpr):
            return StringType()
        elif isinstance(expr, CombineExpr):
            lt = self._check_expr(expr.left)
            rt = self._check_expr(expr.right)
            l_bool, r_bool = isinstance(lt, BoolType), isinstance(rt, BoolType)
            l_any, r_any = isinstance(lt, AnyType), isinstance(rt, AnyType)
            # A bool combined with a known non-bool is a malformed predicate:
            # reject it statically so it fails closed rather than coercing at
            # runtime. (review F3)
            mixed_boolean = (l_bool and not r_bool and not r_any) or (
                r_bool and not l_bool and not l_any
            )
            if mixed_boolean:
                self.errors.append(
                    make_error(
                        "E022",
                        span=expr.span,
                        op=expr.op,
                        expected="Bool",
                        found=type_to_string(rt if l_bool else lt),
                    )
                )
            combine_result: Type
            if mixed_boolean or (l_bool and r_bool):
                combine_result = BoolType()
            # The outer collection is fresh, while its element values may alias.
            elif isinstance(lt, ReservoirType) and isinstance(rt, ReservoirType):
                combine_result = ReservoirType(unify(lt.inner_type, rt.inner_type))
            elif isinstance(lt, DictType) and isinstance(rt, DictType):
                combine_result = DictType(
                    unify(lt.key_type, rt.key_type), unify(lt.value_type, rt.value_type)
                )
            else:
                combine_result = AnyType()
            if self._expression_instructions is not None:
                self._expression_instructions[id(expr)] = CombineInstruction(
                    expr.op, expr.left, expr.right, lt, rt, combine_result
                )
            return combine_result
        self._unsupported(expr, f"unsupported expression: {type(expr).__name__}")
        return ErrorType()


def check_ast(
    ast: Program,
    effect_warnings: bool = False,
    *,
    mode: str | None = None,
    allow_ungoverned: bool = False,
) -> list[Diagnostic]:
    """Convenience function to type-check a Program AST."""
    checker = Checker(
        effect_warnings=effect_warnings, mode=mode, allow_ungoverned=allow_ungoverned
    )
    return checker.check_all(ast)

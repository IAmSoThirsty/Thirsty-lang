"""
Thirsty-Lang Tree-Walking Interpreter
Evaluates Thirsty-Lang AST programs with full environment scoping,
governance enforcement, tail-call optimization, and async support.
"""

import operator
import os
import sys
from collections.abc import Callable, Collection
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum
from functools import partial, wraps
from pathlib import Path
from threading import RLock
from types import FunctionType as PythonFunction
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, cast

from utf.tarl.broker import CapabilityBroker
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlProof
from utf.thirsty_lang import (
    async_dns,
    async_https,
    dns_tools,
    grapheme_tools,
    https_stream,
    https_tools,
    task_operations,
)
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
    TypeAliasDecl,
    TypeTest,
    UnaryOp,
    VariableDecl,
    WhileStmt,
    comprehension_clauses,
)
from utf.thirsty_lang.call_arguments import argument_order, validate_defaults
from utf.thirsty_lang.effect_bounds import (
    EffectBound,
    checked_effects,
    intersect_effects,
)
from utf.thirsty_lang.enum_values import EnumLayout, EnumValue, GuestEnum
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionError,
    ExecutionLimits,
    charge_network,
    check_integer_arithmetic,
    execution_diagnostic_token,
    resolve_execution_mode,
)
from utf.thirsty_lang.generator_cursor import GeneratorCursor, managed_iteration
from utf.thirsty_lang.governed_values import NativeValueRegistry
from utf.thirsty_lang.js_input import FILE_CHUNKS_MODULE, FILE_LINES_MODULE
from utf.thirsty_lang.module_system import (
    BUILTINS,
    SENSITIVE_STDLIB_CAPABILITIES,
    LockedImports,
    _OrderedSet,
    check_native_dictionary_key,
    collection_contains,
    collection_get,
    resolve_import,
    validate_stdlib_exports,
)
from utf.thirsty_lang.mutable_contracts import (
    MutableContracts,
    check_dictionary_entry,
    checked_removal,
    checked_setitem,
    matches_runtime_type,
)
from utf.thirsty_lang.range_value import RangeValue
from utf.thirsty_lang.result_value import ResultValue
from utf.thirsty_lang.sequence_comparison import compare_values
from utf.thirsty_lang.sequences import (
    check_sequence_concatenation,
    get_slice,
    repeat_sequence,
    set_index,
)
from utf.thirsty_lang.source_diagnostics import guest_source_name, record_location
from utf.thirsty_lang.source_limits import (
    SourceImportBudget,
    check_source_text,
    read_source_text,
)
from utf.thirsty_lang.stdin_input import read_stdin_line
from utf.thirsty_lang.stdout_audit import (
    PublicationDispatch,
    PublicationIntentDenied,
    require_unprotected_audit_destination,
)
from utf.thirsty_lang.stdout_display import format_stdout
from utf.thirsty_lang.task_scope import TaskAuthorization
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.typesys import (
    TYPE_NAME_MAP,
    TYPE_TEST_TARGETS,
    AnyType,
    BytesType,
    DecimalType,
    EnumType,
    FountainType,
    FunctionType,
    GenericType,
    InterfaceType,
    RangeType,
    StringType,
    StructType,
    TaskJoinType,
    Type,
    TypeAlias,
    compile_type_alias,
    type_from_name,
)
from utf.thirsty_lang.unfold_value import UNFOLD_MODULE, UnfoldValue

_COMPARISONS = {
    TokenType.EQEQ: operator.eq,
    TokenType.NE: operator.ne,
    TokenType.LT: operator.lt,
    TokenType.LE: operator.le,
    TokenType.GT: operator.gt,
    TokenType.GE: operator.ge,
}

_OMITTED_ARGUMENT = object()

_PURE_EXECUTION: ContextVar[bool] = ContextVar("thirsty_pure_execution", default=False)


@dataclass(frozen=True)
class _ExecutionFrame:
    owner: Any
    governed: bool
    pure: bool
    strict: bool
    effects: EffectBound | None = None


_EXECUTION_FRAMES: ContextVar[tuple[_ExecutionFrame, ...]] = ContextVar(
    "thirsty_execution_frames", default=()
)


def _merge_execution_frames(frames):
    merged: dict[int, _ExecutionFrame] = {}
    for frame in frames:
        key = id(frame.owner)
        previous = merged.get(key)
        merged[key] = (
            frame
            if previous is None
            else _ExecutionFrame(
                frame.owner,
                previous.governed or frame.governed,
                previous.pure or frame.pure,
                previous.strict or frame.strict,
                intersect_effects(previous.effects, frame.effects),
            )
        )
    return tuple(merged.values())


@contextmanager
def _execution_scope(frames):
    combined = _merge_execution_frames((*_EXECUTION_FRAMES.get(), *frames))
    _check_imported_sources(combined)
    token = _EXECUTION_FRAMES.set(combined)
    pure_token = _PURE_EXECUTION.set(
        _PURE_EXECUTION.get() or any(frame.pure for frame in combined)
    )
    try:
        yield
    finally:
        _PURE_EXECUTION.reset(pure_token)
        _EXECUTION_FRAMES.reset(token)


@dataclass
class _ExecutionRestrictions:
    """Live configuration shared by a module and all its imported closures."""

    tarl_runtime: Any = None
    authority: Any = None
    verified_authority: Any = None
    path_guard: Any = None
    authority_authenticated: bool = False
    authority_grants: tuple[str, ...] = ()
    hardened: bool = False
    locked_imports: Any = None
    revision: int = 0
    lock: Any = field(default_factory=RLock, repr=False, compare=False)
    native_values: NativeValueRegistry = field(default_factory=NativeValueRegistry)
    mutable_contracts: MutableContracts = field(default_factory=MutableContracts)


class _LockIdentity(NamedTuple):
    root: Path
    fingerprint: str
    runtime: str
    digest: str


@dataclass(frozen=True, slots=True)
class _ImportedSource:
    """Identity of the bytes admitted for a reference source module."""

    path: Path
    providers: tuple[_ExecutionRestrictions, ...]
    identity: _LockIdentity | None

    @classmethod
    def capture(cls, path: Path, bindings):
        providers = []
        identity = None
        for restrictions, lock in bindings:
            if type(lock) is not LockedImports:
                continue
            candidate = cls._identity(lock, path)
            if identity is not None and candidate != identity:
                raise GovernanceViolation(str(path), "conflicting source locks")
            identity = candidate
            providers.append(restrictions)
        return cls(path, tuple(providers), identity)

    @staticmethod
    def _identity(lock: LockedImports, path: Path) -> _LockIdentity:
        try:
            return _LockIdentity(
                lock.root,
                lock.verified_fingerprint(),
                lock.lock["runtime_integrity"],
                lock.source_integrity(path),
            )
        except (ImportError, KeyError, TypeError, ValueError) as error:
            raise GovernanceViolation(
                str(path), "defining source or active lock inventory is invalid"
            ) from error

    def check(self, current: dict[int, LockedImports]) -> None:
        if any(id(provider) not in current for provider in self.providers):
            raise GovernanceViolation(str(self.path), "defining source lock withdrawn")
        for lock in current.values():
            if (
                self.identity is None
                or self._identity(lock, self.path) != self.identity
            ):
                raise GovernanceViolation(
                    str(self.path), "defining source does not match the active lock"
                )


def _check_imported_sources(frames: tuple[_ExecutionFrame, ...]) -> None:
    """Require every original provider and every active native lock to agree."""
    if not any(frame.owner._imported_source is not None for frame in frames):
        return
    current = {
        id(frame.owner._restrictions): lock
        for frame in frames
        if type(lock := frame.owner.locked_imports) is LockedImports
    }
    for frame in frames:
        origin = frame.owner._imported_source
        if origin is not None:
            origin.check(current)


@dataclass
class StructInstance:
    """A nominal record; fields can be assigned but cannot be added silently."""

    declaration: StructDecl
    fields: dict[str, Any]
    type_environment: "Environment"
    native_identity: Any = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class InterfaceInstance:
    """A nominal implementation with an immutable method table."""

    descriptor: InterfaceType
    methods: MappingProxyType[str, Callable[..., object]]

    def __repr__(self) -> str:
        return f"<{self.descriptor.name} interface>"


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _SourceNamespace:
    """A local module's export snapshot, with identity per import instance."""

    exports: MappingProxyType[str, object]
    fountain_exports: frozenset[str]

    def __getitem__(self, name: object) -> object:
        if type(name) is not str:
            raise TypeError("Module export name must be a String")
        return self.exports[name]

    def __repr__(self) -> str:
        return "<module>"


class _LoopTransfer(Exception):
    def __init__(self, operation: str) -> None:
        super().__init__(operation)
        self.operation = operation


class ReturnException(Exception):
    """Used for control flow to unwind non-tail-called returns."""

    def __init__(self, value):
        self.value = value


class SpillageException(Exception):
    """Represents an error thrown via throw/spillage."""

    def __init__(self, value):
        self.value = value
        super().__init__(str(value))


def _native_output_method(target: str) -> str | None:
    """Return the public operation name without the message used for policy checks."""
    for module in ("thirst::log", "thirst::test"):
        for member in SENSITIVE_STDLIB_CAPABILITIES[module]:
            method = f"{module}.{member}"
            if target == method or target.startswith(method + ":"):
                return method
    return None


class GovernanceViolation(Exception):
    """Raised when a governed function is denied at runtime.

    Carries the governed function name, a human-readable reason, and the
    optional ``TarlProof`` produced when the denial came from the policy
    engine, so callers (the CLI) can surface the proof certificate.
    """

    def __init__(self, name: str, reason: str, proof=None):
        # The decision and its proof still bind the full target. A matched
        # policy condition can also quote the message, so hide both fields.
        if name.startswith("write thirst::"):
            method = _native_output_method(name.removeprefix("write "))
            if method is not None:
                name = f"write {method}"
                reason = "native output was not authorized"
        self.name = name
        self.reason = reason
        self.proof = proof
        super().__init__(f"governance denied: {name}: {reason}")


class Environment:
    """Scoped variable storage."""

    def __init__(self, parent: "Environment | None" = None):
        self.parent = parent
        self.vars: dict[str, object] = {}
        self.mutable: dict[str, bool] = {}
        self.contracts: dict[str, tuple[MutableContracts, Type]] = {}
        self.pending_nominals: dict[str, Stmt] = {}
        self.type_aliases: dict[str, TypeAlias | None] = {}
        self.source_origins: dict[str, Literal["namespace", "fountain", "member"]] = {}

    def define(
        self,
        name: str,
        value: object,
        is_mut: bool = False,
        *,
        source_origin: Literal["namespace", "fountain", "member"] | None = None,
    ):
        self.contracts.pop(name, None)
        self.vars[name] = value
        self.mutable[name] = is_mut
        if source_origin is None:
            self.source_origins.pop(name, None)
        else:
            self.source_origins[name] = source_origin

    def get(self, name: str) -> object:
        if name in self.vars:
            return self.vars[name]
        if self.parent:
            return self.parent.get(name)
        raise NameError(f"Undefined variable: '{name}'")

    def set(self, name: str, value: object):
        if name in self.vars:
            if not self.mutable.get(name, False):
                raise TypeError(f"Cannot assign to immutable variable: '{name}'")
            if name in self.contracts:
                registry, expected = self.contracts[name]
                registry.bind(((value, expected),))
            self.vars[name] = value
            return
        if self.parent:
            self.parent.set(name, value)
            return
        raise NameError(f"Undefined variable: '{name}'")

    def has(self, name: str) -> bool:
        return name in self.vars or bool(self.parent and self.parent.has(name))

    def source_origin(
        self, name: str
    ) -> Literal["namespace", "fountain", "member"] | None:
        if name in self.vars:
            return self.source_origins.get(name)
        return self.parent.source_origin(name) if self.parent else None

    def annotation_binding(
        self,
        name: str,
        *,
        contract_only: bool = False,
        require_initialized: bool = False,
    ) -> object:
        pending = self.pending_nominals.get(name)
        if pending is not None:
            if isinstance(pending, ClassDecl) and not require_initialized:
                # Contracts may identify a declaration before its value exists.
                return pending
            if contract_only and not (
                isinstance(pending, InterfaceDecl)
                or (isinstance(pending, EnumDecl) and pending.payloads)
            ):
                return None
            raise TypeError(f"Nominal type '{name}' has not been initialized")
        if name in self.vars:
            value = self.vars[name]
            if self.mutable.get(name) and Interpreter._fountain_type(value) is not None:
                raise TypeError(
                    f"'{name}' is mutable. Use an immutable constructor alias in a type annotation"
                )
            return value
        return (
            self.parent.annotation_binding(
                name,
                contract_only=contract_only,
                require_initialized=require_initialized,
            )
            if self.parent
            else None
        )

    def type_alias(self, name: str) -> TypeAlias | None:
        if name in self.type_aliases:
            alias = self.type_aliases[name]
            if alias is None:
                raise TypeError(f"Type alias '{name}' has not been declared")
            return alias
        return self.parent.type_alias(name) if self.parent else None

    def enter_scope(self) -> "Environment":
        return Environment(self)

    def __repr__(self):
        return f"Environment({list(self.vars.keys())})"


class FountainInstance:
    """Instance of a fountain (class)."""

    def __init__(self, cls_decl: ClassDecl, env: Environment):
        self.cls_decl = cls_decl
        self.declaration_env = env
        self.fields: dict[str, Any] = {}
        self.methods: dict[str, Any] = {}
        self.execution_frames: tuple[_ExecutionFrame, ...] = ()
        self.interpreter: Any = None
        self.native_identity: Any = None
        for field_spec in cls_decl.fields:
            self.fields[field_spec[0]] = None
        for method in cls_decl.methods:
            self.methods[method.name] = method

    def __repr__(self) -> str:
        return f"<{self.cls_decl.name} fountain>"

    def get_field(self, name: str) -> object:
        if name in self.fields:
            return self.fields[name]
        raise NameError(f"Undefined field: '{name}'")

    def set_field(self, name: str, value: object):
        if name in self.fields:
            if self.interpreter is not None:
                annotation = next(
                    spec[1] for spec in self.cls_decl.fields if spec[0] == name
                )
                self.interpreter._accept_container(
                    value, annotation, self.declaration_env, check_scalars=True
                )
            self.fields[name] = value
        else:
            raise NameError(f"Undefined field: '{name}'")


if TYPE_CHECKING:
    from utf.thirsty_lang.governed_values import GovernedCheckpoint
    from utf.thirsty_lang.source_debugger import SourceDebugger


class Interpreter:
    """Tree-walking interpreter with TCO, governance, and async support."""

    def __init__(
        self,
        opt_level: int = 0,
        debug_mode: bool = False,
        *,
        allow_ungoverned: bool = False,
        execution_limits: ExecutionLimits | None = None,
        debugger: "SourceDebugger | None" = None,
    ):
        semantic, governed = resolve_execution_mode(allow_ungoverned=allow_ungoverned)
        self._allow_ungoverned = allow_ungoverned
        self._execution_governed = governed
        self._restrictions = _ExecutionRestrictions()
        self._imported_source: _ImportedSource | None = None
        self.source_directory = Path.cwd()
        self._import_stack: tuple[Path, ...] = ()
        self._diagnostic_paths: tuple[Path, ...] = ()
        self.env = Environment()
        self.opt_level = opt_level
        self.debug_mode = debug_mode
        self._debugger = debugger
        self.tco_enabled = opt_level >= 1
        self.mode = semantic
        self._execution_domain = ExecutionDomain(execution_limits)
        # Governance wiring (Part A): optional policy engine + authority context.
        self.tarl_runtime = None
        self.authority = None
        # The verified credential (if any) behind ``authority``, retained so the
        # capability broker can be built with the same authenticity it sees here.
        self._verified_authority: Any = None
        # Optional filesystem confinement for governed file capabilities; when
        # set, ``thirst::fs`` targets are confined to these roots (C042).
        self.path_guard: Any = None
        # Authority provenance: a bare string authority is self-asserted
        # (authenticated=False, no grants); a verified signed claim sets these.
        self.authority_authenticated = False
        self.authority_grants: tuple[str, ...] = ()
        # Hardened posture: when True, governed gates additionally require an
        # authenticated authority and Ed25519-signed proofs, or they fail closed.
        self.hardened = False
        self._last_proof: Any = None
        self._register_builtins()
        if self.opt_level >= 2:
            self._inline_simple_builtins()
        if self.opt_level >= 3:
            self._precompute_constants()

    @property
    def executor(self):
        """The scheduler shared with file imports; prefer close() for teardown."""
        return self._execution_domain.executor

    @property
    def execution_limits(self) -> ExecutionLimits:
        return self._execution_domain.limits

    def cancel(self) -> bool:
        """Cooperatively stop this interpreter's active logical execution."""
        return self._execution_domain.cancel()

    def close(self):
        """Close the idle interpreter/import graph, preserving borrowed TARL."""
        self._execution_domain.close()
        self._restrictions.mutable_contracts.clear()

    def __enter__(self):
        with self._execution_domain.enter():
            return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _governance_is_required(self) -> bool:
        return (
            not self._allow_ungoverned
            or self._execution_governed
            or self.mode == "governed"
            or self.hardened
            or self.tarl_runtime is not None
            or any(
                frame.owner is self and frame.governed
                for frame in _EXECUTION_FRAMES.get()
            )
        )

    def _execution_frame(self, effects: EffectBound | None = None) -> _ExecutionFrame:
        return _ExecutionFrame(
            self,
            self._governance_is_required(),
            self.mode == "pure" or _PURE_EXECUTION.get(),
            self.mode == "strict"
            or any(frame.strict for frame in _EXECUTION_FRAMES.get()),
            effects,
        )

    def _policy_binding_key(self):
        authority = self.authority
        authority_key = authority if type(authority) is str else id(authority)
        grants = self.authority_grants
        grants_key = (
            grants
            if type(grants) is tuple and all(type(item) is str for item in grants)
            else id(grants)
        )
        return (
            id(self.tarl_runtime),
            authority_key,
            id(self._verified_authority),
            bool(self.authority_authenticated),
            grants_key,
            bool(self.hardened),
            id(self.path_guard),
        )

    def _bind_callable(
        self,
        function,
        frames=None,
        *,
        effects: EffectBound | None = None,
        parameters: tuple[str, ...] | None = None,
        required: int | None = None,
        signature: Callable[[], FunctionType] | None = None,
    ):
        """Retain defining restrictions while adding those of every caller."""
        captured = _merge_execution_frames(
            (*_EXECUTION_FRAMES.get(), self._execution_frame(effects))
            if frames is None
            else frames
        )

        @wraps(function)
        def bound(*args, **kwargs):
            with self._execution_domain.enter(call=True), ExitStack() as claims:
                for frame in captured:
                    claims.enter_context(frame.owner._execution_domain.enter())
                with (
                    _execution_scope(captured),
                    self._restrictions.mutable_contracts.active(),
                ):
                    return function(*args, **kwargs)

        if parameters is not None:
            bound.__dict__["_thirsty_parameters"] = (
                parameters,
                len(parameters) if required is None else required,
            )
        if signature is not None:
            bound.__dict__["_thirsty_callable_signature"] = signature
        return bound

    def _import_bindings(self):
        providers = {
            id(frame.owner._restrictions): frame.owner._restrictions
            for frame in (*_EXECUTION_FRAMES.get(), self._execution_frame())
        }
        return tuple((owner, owner.locked_imports) for owner in providers.values())

    def _active_import_locks(self, bindings=None):
        if bindings is None:
            bindings = self._import_bindings()
        distinct = {id(lock): lock for _, lock in bindings if lock is not None}
        return list(distinct.values())

    @property
    def tarl_runtime(self):
        return self._restrictions.tarl_runtime

    @tarl_runtime.setter
    def tarl_runtime(self, value):
        with self._restrictions.lock:
            self._restrictions.tarl_runtime = value
            self._restrictions.revision += 1

    @property
    def authority(self):
        return self._restrictions.authority

    @authority.setter
    def authority(self, value):
        with self._restrictions.lock:
            self._restrictions.authority = value
            self._restrictions.revision += 1

    @property
    def _verified_authority(self):
        return self._restrictions.verified_authority

    @_verified_authority.setter
    def _verified_authority(self, value):
        with self._restrictions.lock:
            self._restrictions.verified_authority = value
            self._restrictions.revision += 1

    @property
    def authority_authenticated(self):
        return self._restrictions.authority_authenticated

    @authority_authenticated.setter
    def authority_authenticated(self, value):
        with self._restrictions.lock:
            self._restrictions.authority_authenticated = value
            self._restrictions.revision += 1

    @property
    def authority_grants(self):
        return self._restrictions.authority_grants

    @authority_grants.setter
    def authority_grants(self, value):
        with self._restrictions.lock:
            self._restrictions.authority_grants = value
            self._restrictions.revision += 1

    @property
    def hardened(self):
        return self._restrictions.hardened

    @hardened.setter
    def hardened(self, value):
        with self._restrictions.lock:
            self._restrictions.hardened = value
            self._restrictions.revision += 1

    @property
    def path_guard(self):
        return self._restrictions.path_guard

    @path_guard.setter
    def path_guard(self, value):
        with self._restrictions.lock:
            self._restrictions.path_guard = value
            self._restrictions.revision += 1

    @property
    def locked_imports(self):
        return self._restrictions.locked_imports

    @locked_imports.setter
    def locked_imports(self, value):
        with self._restrictions.lock:
            self._restrictions.locked_imports = value
            self._restrictions.revision += 1

    def set_locked(self, context) -> "Interpreter":
        """Bind a content-verifying import context, including for child modules."""
        self.locked_imports = context
        return self

    def _authorization_snapshot(self):
        restrictions = self._restrictions
        with restrictions.lock:
            return restrictions, restrictions.revision, self.mode

    def _changed_authorization(self, snapshot, action: str, target: str):
        restrictions, revision, mode = snapshot
        with restrictions.lock:
            changed = (
                self._restrictions is not restrictions
                or restrictions.revision != revision
                or self.mode != mode
            )
        if not changed:
            return None
        from utf.tarl.spec import TarlVerdict

        reason = "authority binding changed during authorization"
        proof = self._make_decision_proof(
            source="<fail-closed: authority binding changed>",
            context={"action": action, "target": str(target)},
            verdict=TarlVerdict.DENY,
            matched_condition="",
            trace=[
                {"kind": "authority-binding-change", "matched": False, "reason": reason}
            ],
        )
        self._last_proof = proof
        return GovernanceViolation(f"{action} {target}", reason, proof)

    def _precompute_constants(self):
        """Opt level 3: Pre-compute constant expressions at init time."""
        self._const_cache = {}

    def _inline_simple_builtins(self):
        """Opt level 2: Inline simple builtin functions for faster execution."""
        self._inlineable_builtins = set()
        for name in ("length", "size", "abs", "print", "pour", "push", "pop", "flood"):
            if name in self.env.vars:
                self._inlineable_builtins.add(name)

    def _register_builtins(self):
        """Register builtin functions in the global environment."""
        builtins_map = {
            **BUILTINS,
            "contains": self._builtin_contains,
            "get": self._builtin_get,
            "print": self._builtin_print,
            "pour": self._builtin_pour,
        }
        self._builtin_callables = {}
        for name, func in builtins_map.items():
            bound = self._bind_callable(func, frames=())
            self._builtin_callables[id(bound)] = bound
            self.env.define(name, bound, is_mut=False)

    def _publish_stdout(self, *args, target: str = "stdout") -> None:
        self._execution_domain.prepare_stdout()
        with PublicationDispatch() as dispatch:
            try:
                self._gate_capability("write", target, publication_dispatch=dispatch)
            except PublicationIntentDenied as exc:
                raise GovernanceViolation(f"write {target}", str(exc)) from exc

            text = format_stdout(args, self._execution_domain.check_stdout_size)
            self._execution_domain.prepare_stdout(text)
            if not dispatch.audited:
                print(text, end="")
                return

            def write_and_flush() -> None:
                stream = sys.stdout
                if stream.write(text) != len(text):
                    raise OSError("Short stdout write")
                stream.flush()

            dispatch.publish(write_and_flush)

    @staticmethod
    def _builtin_get(value: object, index: object) -> object:
        if type(value) is _SourceNamespace:
            return value[index]
        return collection_get(value, index)

    def _builtin_contains(self, value: object, item: object) -> bool:
        return collection_contains(self._iteration_source(value), item)

    def _builtin_print(self, *args):
        self._publish_stdout(*args)
        return args[-1] if args else None

    def _builtin_pour(self, *args):
        self._publish_stdout(*args)
        return args[-1] if args else None

    def interpret(
        self, ast: Program, mode: str | None = None, force_mode: bool = False
    ) -> object:
        """Interpret an entire Program AST.

        Governance is required unless the trusted host explicitly opted out.
        ``force_mode`` selects source semantics in place of the declared mode;
        neither option can remove a declared or inherited governance floor.
        """
        return self._interpret_bound(ast, mode, force_mode, None)

    def interpret_shield(self, source: str, run, *, mode: str | None = None):
        """Run the exact source/site bound to a host-owned ShieldRun."""
        if self._debugger is not None:
            raise ValueError("The source debugger requires a non-shield module")
        from utf.thirsty_lang.lexer import Lexer
        from utf.thirsty_lang.parser import Parser
        from utf.thirsty_lang.shield import ShieldDenied
        from utf.thirsty_lang.shield_profile import module_shield

        source = source.replace("\r\n", "\n").replace("\r", "\n")
        lexer = Lexer(source)
        parser = Parser(lexer.lex())
        ast = parser.parse()
        block = module_shield(ast)
        if lexer.errors or parser.errors or block is None:
            raise ValueError("expected a complete governed shield module")
        if not run.matches(source, block.span[:2]):
            raise ShieldDenied("shield source or site does not match the run")
        return self._interpret_bound(ast, mode, False, run)

    def _interpret_bound(self, ast, mode, force_mode, run):
        nested = any(frame.owner is self for frame in _EXECUTION_FRAMES.get())
        with self._execution_domain.enter():
            previous_mode = self.mode, self._execution_governed
            try:
                return self._interpret_program(ast, mode, force_mode, run)
            finally:
                if nested:
                    self.mode, self._execution_governed = previous_mode

    def _interpret_program(self, ast, mode, force_mode, run):
        from utf.thirsty_lang.shield_profile import module_shield

        self.mode, self._execution_governed = resolve_execution_mode(
            ast.header.mode if ast.header else None,
            mode,
            allow_ungoverned=self._allow_ungoverned,
            force_mode=force_mode,
        )
        if (
            self.hardened or getattr(self.tarl_runtime, "_require_audit", False)
        ) and not self._governance_is_required():
            raise GovernanceViolation(
                "<module>",
                "hardened or required-audit execution requires governed mode",
            )
        # Fail-closed: a governed program the parser flagged as malformed must
        # not execute. The parser already discarded its statements; refuse the
        # whole program with a denial proof rather than running an empty body.
        if self._governance_is_required() and getattr(ast, "parse_failed", False):
            from utf.tarl.spec import TarlVerdict

            proof = self._make_decision_proof(
                source="<fail-closed: governed module failed to parse>",
                context={"action": "execute", "reason": "parse_failed"},
                verdict=TarlVerdict.DENY,
                matched_condition="",
                trace=[
                    {
                        "kind": "fail-closed",
                        "action": "execute",
                        "reason": "governed module had parse errors; execution refused",
                    }
                ],
            )
            self._last_proof = proof
            raise GovernanceViolation(
                "<module>",
                "fail-closed: governed module failed to parse; refusing to "
                "execute recovered statements",
                proof,
            )
        if getattr(ast, "parse_failed", False):
            raise RuntimeError("module failed to parse; refusing recovered statements")
        result = None
        pure_token = _PURE_EXECUTION.set(_PURE_EXECUTION.get() or self.mode == "pure")
        try:
            with (
                _execution_scope((self._execution_frame(),)),
                self._restrictions.mutable_contracts.active(),
            ):
                block = module_shield(ast)
                if block is not None:
                    self._execute_stdout_shield(block, run)
                    return None
                # The checker resolves these names before values exist. Block
                # annotation fallback until each declaration has run.
                self.env.pending_nominals.update(
                    (stmt.name, stmt)
                    for stmt in ast.stmts
                    if isinstance(
                        stmt, (EnumDecl, StructDecl, InterfaceDecl, ClassDecl)
                    )
                )
                result = self._execute_module_statements(ast.stmts)
        except ReturnException as e:
            result = e.value
        finally:
            _PURE_EXECUTION.reset(pure_token)
        return result

    def _execute_module_statements(self, statements: list[Stmt]) -> object:
        environment = self.env
        declarations = [
            stmt.name for stmt in statements if isinstance(stmt, TypeAliasDecl)
        ]
        aliases = {
            name: alias
            for name, alias in environment.type_aliases.items()
            if alias is not None
        }
        seen = set(aliases)
        for name in declarations:
            if name in seen or name in environment.pending_nominals:
                raise TypeError(f"duplicate type name '{name}'")
            seen.add(name)
        environment.type_aliases.update(dict.fromkeys(declarations))
        nominals: dict[str, Type] = {}
        result: object = None
        try:
            for stmt in statements:
                if isinstance(stmt, TypeAliasDecl):
                    self._checkpoint_statement(stmt)
                    try:
                        alias = compile_type_alias(
                            stmt.name,
                            stmt.parameters,
                            stmt.target,
                            nominals=nominals,
                            aliases=aliases,
                        )
                    except ValueError as exc:
                        raise TypeError(
                            f"Invalid type alias '{stmt.name}': {exc}"
                        ) from exc
                    aliases[stmt.name] = environment.type_aliases[stmt.name] = alias
                    result = None
                else:
                    result = self._execute(stmt)
                    if isinstance(result, (ReturnException, SpillageException)):
                        break
                    if declarations and isinstance(
                        stmt, (EnumDecl, StructDecl, InterfaceDecl, ClassDecl)
                    ):
                        descriptor = self._annotation_leaf(stmt.name, environment)
                        if descriptor is not None:
                            nominals[stmt.name] = descriptor
        finally:
            for name in declarations:
                if environment.type_aliases[name] is None:
                    environment.type_aliases.pop(name)
        return result

    def _record_error_location(self, error: Exception, node: Stmt | Expr) -> None:
        token = execution_diagnostic_token()
        if token is not None and not isinstance(
            error, (ExecutionError, GovernanceViolation, ReturnException, _LoopTransfer)
        ):
            record_location(
                error, token, self._diagnostic_paths, node.span, debug=self.debug_mode
            )

    def _execute(self, stmt: Stmt) -> object:
        """Execute a statement. Returns a value for expressions or None."""
        pure_token = _PURE_EXECUTION.set(_PURE_EXECUTION.get() or self.mode == "pure")
        try:
            return self._execute_impl(stmt)
        except Exception as error:
            self._record_error_location(error, stmt)
            raise
        finally:
            _PURE_EXECUTION.reset(pure_token)

    def _evaluate(self, expr: Expr) -> Any:
        """Evaluate an expression and return its value."""
        pure_token = _PURE_EXECUTION.set(_PURE_EXECUTION.get() or self.mode == "pure")
        try:
            return self._evaluate_impl(expr)
        except Exception as error:
            self._record_error_location(error, expr)
            raise
        finally:
            _PURE_EXECUTION.reset(pure_token)

    def _checkpoint_statement(self, stmt: Stmt) -> None:
        """Charge a guest statement and honor a host debugger before its effect."""
        self._execution_domain.checkpoint(step=True)
        debugger = self._debugger
        if debugger is not None and not isinstance(stmt, BlockStmt) and stmt.span:
            source = guest_source_name(self._diagnostic_paths)
            if not debugger.before_statement(source, stmt.span[0], stmt.span[1]):
                self._execution_domain.cancel()
            self._execution_domain.checkpoint()

    def _execute_impl(self, stmt: Stmt) -> object:
        """Execute a statement. Returns a value for expressions or None."""
        self._checkpoint_statement(stmt)
        try:
            return self._execute_node(stmt)
        finally:
            self._execution_domain.checkpoint()

    def _execute_node(self, stmt: Stmt) -> object:
        if isinstance(stmt, BlockStmt):
            return self._execute_block(stmt)
        elif isinstance(stmt, ExprStmt):
            return self._evaluate(stmt.expr)
        elif isinstance(stmt, VariableDecl):
            return self._execute_variable_decl(stmt)
        elif isinstance(stmt, AssignStmt):
            return self._execute_assign(stmt)
        elif isinstance(stmt, SymbolStmt):
            return self._execute_symbol_stmt(stmt)
        elif isinstance(stmt, IfStmt):
            return self._execute_if(stmt)
        elif isinstance(stmt, MatchStmt):
            branch, scope = self._match_branch(stmt)
            previous = self.env
            self.env = scope
            try:
                return self._execute(branch)
            finally:
                self.env = previous
        elif isinstance(stmt, WhileStmt):
            return self._execute_conditional_loop(stmt.condition, stmt.body)
        elif isinstance(stmt, CStyleForStmt):
            return self._execute_cstyle_for(stmt)
        elif isinstance(stmt, LoopControlStmt):
            raise _LoopTransfer(stmt.operation)
        elif isinstance(stmt, ForStmt):
            return self._execute_for(stmt)
        elif isinstance(stmt, TimesStmt):
            return self._execute_times(stmt)
        elif isinstance(stmt, ReturnStmt):
            return self._execute_return(stmt)
        elif isinstance(stmt, PourStmt):
            return self._execute_pour(stmt)
        elif isinstance(stmt, SipStmt):
            return self._execute_sip(stmt)
        elif isinstance(stmt, ImportStmt):
            return self._execute_import(stmt)
        elif isinstance(stmt, FunctionDecl):
            return self._execute_function_decl(stmt)
        elif isinstance(stmt, ClassDecl):
            return self._execute_class_decl(stmt)
        elif isinstance(stmt, SpillageStmt):
            return self._execute_spillage(stmt)
        elif isinstance(stmt, CleanupStmt):
            return self._execute_cleanup(stmt)
        elif isinstance(stmt, ThrowStmt):
            return self._execute_throw(stmt)
        elif isinstance(stmt, SecurityBlock):
            return self._execute_security_block(stmt)
        elif isinstance(stmt, CascadeCall):
            return self._execute_cascade(stmt)
        elif isinstance(stmt, MorphDef):
            return self._execute_morph(stmt)
        elif isinstance(stmt, DefendStrat):
            raise NotImplementedError(
                "defend strategies have no enforcement implementation"
            )
        elif isinstance(stmt, TypeAliasDecl):
            raise TypeError("Type alias declarations require module scope")
        elif isinstance(stmt, EnumDecl):
            if len(stmt.variants) != len(set(stmt.variants)):
                raise TypeError(f"duplicate variant in enum '{stmt.name}'")
            if stmt.payloads:
                return self._execute_payload_enum(stmt)
            # Here Enum's functional API creates a class, not a member lookup.
            declare = cast(Callable[[str, dict[str, str]], type[GuestEnum]], GuestEnum)
            enum_type = declare(
                stmt.name, {variant: variant for variant in stmt.variants}
            )
            native_identity = self._restrictions.native_values.register(
                enum_type, "enum", stmt.name
            )
            enum_type._thirsty_native_identity = native_identity  # type: ignore[attr-defined]
            enum_type._thirsty_callable_signature = lambda: FunctionType(  # type: ignore[attr-defined]
                [StringType()], EnumType(stmt.name, declaration_id=enum_type)
            )
            self.env.define(stmt.name, enum_type)
            self.env.pending_nominals.pop(stmt.name, None)
            return enum_type
        elif isinstance(stmt, StructDecl):
            return self._execute_struct_decl(stmt)
        elif isinstance(stmt, InterfaceDecl):
            return self._execute_interface_decl(stmt)
        elif isinstance(stmt, GovernedFunctionDecl):
            return self._execute_governed_function_decl(stmt)
        elif isinstance(stmt, ShadowThirstMutation):
            return self._execute_shadow_thirst(stmt)
        raise NotImplementedError(f"unsupported statement: {type(stmt).__name__}")

    def _execute_block(self, block: BlockStmt) -> object:
        old_env = self.env
        self.env = self.env.enter_scope()
        result = None
        try:
            for stmt in block.statements:
                result = self._execute(stmt)
                if isinstance(result, (ReturnException, SpillageException)):
                    break
        finally:
            self.env = old_env
        return result

    def _execute_variable_decl(self, stmt: VariableDecl) -> object:
        if (
            self.mode == "strict"
            or any(frame.strict for frame in _EXECUTION_FRAMES.get())
        ) and stmt.init_expr is None:
            raise RuntimeError(
                f"'strict' module requires '{stmt.name}' to be initialized"
            )
        value = None
        if stmt.init_expr:
            value = self._evaluate(stmt.init_expr)
        # Keep the same binding contract for the initializer and later writes.
        expected = self._container_type(stmt.var_type, self.env, check_scalars=True)
        if expected is not None and stmt.init_expr is not None:
            self._restrictions.mutable_contracts.bind(((value, expected),))
        source_origin: Literal["namespace", "fountain", "member"] | None = None
        if stmt.var_type is None and not stmt.is_mut:
            init = stmt.init_expr
            if isinstance(init, Identifier):
                source_origin = self.env.source_origin(init.name)
            elif (
                isinstance(init, MemberAccess)
                and isinstance(init.obj, Identifier)
                and self.env.source_origin(init.obj.name) == "namespace"
            ):
                namespace = self.env.get(init.obj.name)
                assert type(namespace) is _SourceNamespace
                source_origin = (
                    "fountain"
                    if init.member in namespace.fountain_exports
                    else "member"
                )
        self.env.define(
            stmt.name, value, is_mut=stmt.is_mut, source_origin=source_origin
        )
        if expected is not None and stmt.is_mut:
            self.env.contracts[stmt.name] = (
                self._restrictions.mutable_contracts,
                expected,
            )
        return None  # drink is a statement, not an expression — no value propagation

    def _execute_assign(self, stmt: AssignStmt) -> object:
        if isinstance(stmt.target, SliceExpr):
            raise NotImplementedError("slice assignment is not supported")
        value = self._evaluate(stmt.value)
        if isinstance(stmt.target, Identifier):
            self.env.set(stmt.target.name, value)
        elif isinstance(stmt.target, MemberAccess):
            obj = self._evaluate(stmt.target.obj)
            if isinstance(obj, FountainInstance):
                obj.set_field(stmt.target.member, value)
            elif isinstance(obj, StructInstance):
                self._set_struct_field(obj, stmt.target.member, value)
            elif isinstance(obj, _SourceNamespace):
                raise TypeError("Module exports are read-only")
            elif isinstance(obj, InterfaceInstance):
                raise TypeError("Interface methods are read-only")
            elif isinstance(obj, dict):
                checked_setitem(obj, stmt.target.member, value)
            else:
                raise TypeError(
                    f"Cannot assign member '{stmt.target.member}' on "
                    f"{type(obj).__name__}"
                )
        elif isinstance(stmt.target, Subscript):
            obj = self._evaluate(stmt.target.obj)
            index = self._evaluate(stmt.target.index)
            if isinstance(obj, _SourceNamespace):
                raise TypeError("Module exports are read-only")
            if type(obj) is dict:
                check_native_dictionary_key(index)
            set_index(obj, index, value)
        else:
            raise TypeError(f"invalid assignment target: {type(stmt.target).__name__}")
        return value

    def _execute_symbol_stmt(self, stmt: SymbolStmt) -> object:
        self.env.define(stmt.symbol_name, stmt.symbol_name, is_mut=False)
        return None

    def _match_branch(self, stmt: MatchStmt) -> tuple[BlockStmt, Environment]:
        subject = self._evaluate(stmt.subject)
        constructor = self._evaluate(stmt.constructor)
        layout = self._enum_layout(constructor)
        variants: Collection[str]
        if layout is not None:
            if type(subject) is not EnumValue or subject.layout is not layout:
                raise TypeError("match subject must be a value of the selected enum")
            variants = layout.fields
            variant, items = subject.variant, subject.items
        elif isinstance(constructor, type) and issubclass(constructor, Enum):
            if type(subject) is not constructor:
                raise TypeError("match subject must be a value of the selected enum")
            variants = constructor.__members__
            variant, items = subject.name, ()
        else:
            raise TypeError("match requires an enum constructor after 'as'")
        if len(stmt.cases) != len(variants):
            raise ValueError("match cases must cover every enum variant")
        branches: dict[str, BlockStmt] = {}
        for label, block in stmt.cases:
            self._execution_domain.checkpoint(step=True)
            if label not in variants or label in branches:
                raise ValueError(
                    "match cases must cover every enum variant exactly once"
                )
            if label in stmt.bindings:
                names = stmt.bindings[label]
                arity = len(layout.fields[label]) if layout else 0
                if len(names) != arity or len(set(names)) != arity:
                    raise ValueError(f"Invalid payload bindings for case '{label}'")
            branches[label] = block
        scope = self.env
        if selected_names := stmt.bindings.get(variant):
            scope = scope.enter_scope()
            for name, value in zip(selected_names, items, strict=True):
                scope.define(name, value)
        return branches[variant], scope

    def _execute_if(self, stmt: IfStmt) -> object:
        condition = self._evaluate(stmt.condition)
        if condition:
            return self._execute(stmt.then_block)
        elif stmt.else_block:
            if isinstance(stmt.else_block, IfStmt):
                return self._execute_if(stmt.else_block)
            return self._execute(stmt.else_block)
        return None

    def _execute_conditional_loop(
        self, condition: Expr, body: Stmt, update: Stmt | None = None
    ) -> object:
        result = None
        while self._evaluate(condition):
            try:
                result = self._execute(body)
            except _LoopTransfer as transfer:
                result = None
                if transfer.operation == "break":
                    break
            if update is not None:
                result = self._execute(update)
        return result

    def _execute_cstyle_for(self, stmt: CStyleForStmt) -> object:
        outer = self.env
        self.env = outer.enter_scope()
        try:
            self._execute(stmt.initializer)
            return self._execute_conditional_loop(
                stmt.condition, stmt.body, stmt.update
            )
        finally:
            self.env = outer

    def _iteration_source(self, value: object) -> object:
        if not isinstance(value, FountainInstance) or not isinstance(
            value.cls_decl, IterableFountainDecl
        ):
            return value

        from utf.thirsty_lang.iteration_protocol import require_iterator_method

        method = require_iterator_method(value.cls_decl)
        owner = value.interpreter or self
        bound = owner._bind_fountain_method(value, method)

        def prepare() -> UnfoldValue:
            producer = owner._invoke(bound)
            if type(producer) is not UnfoldValue:
                raise TypeError("Iterable.iterate must return an Unfold")

            def relay(_state):
                with managed_iteration(producer) as items:
                    # Do not delegate close through yield from. The manager
                    # distinguishes ordinary close from terminal abandonment.
                    for item in items:  # noqa: UP028
                        yield item

            def open_cursor(check):
                return GeneratorCursor(relay, owner._bind_callable, check)

            return UnfoldValue(owner._bind_callable(open_cursor))

        # Keep the method and receiver restrictions even when it returns
        # an Unfold constructed earlier by a less restricted caller.
        frame = owner._execution_frame(checked_effects(method.effects))
        return owner._bind_callable(prepare, frames=(*value.execution_frames, frame))()

    def _execute_for(self, stmt: ForStmt) -> object:
        iterable = self._iteration_source(self._evaluate(stmt.iterable))
        result = None
        with managed_iteration(iterable) as cursor:
            for item in cursor:
                old_env = self.env
                self.env = self.env.enter_scope()
                self.env.define(stmt.variable.name, item, is_mut=False)
                try:
                    result = self._execute(stmt.body)
                except _LoopTransfer as transfer:
                    result = None
                    if transfer.operation == "break":
                        break
                finally:
                    self.env = old_env
        return result

    def _evaluate_comprehension(
        self,
        expr: ReservoirComprehension | SetComprehension | DictComprehension,
        collect: Callable[[], None],
    ) -> None:
        clauses = comprehension_clauses(expr)
        count = 0

        def evaluate_clause(index: int) -> None:
            nonlocal count
            clause = clauses[index]
            iterable = self._iteration_source(self._evaluate(clause.iterable))
            with managed_iteration(iterable) as cursor:
                for item in cursor:
                    self._execution_domain.checkpoint(step=True)
                    outer = self.env
                    self.env = outer.enter_scope()
                    try:
                        self.env.define(clause.variable, item, is_mut=False)
                        if clause.condition is not None and not self._evaluate(
                            clause.condition
                        ):
                            continue
                        if index + 1 == len(clauses):
                            self._execution_domain.check_comprehension_entry(count)
                            collect()
                            count += 1
                        else:
                            evaluate_clause(index + 1)
                    finally:
                        self.env = outer

        evaluate_clause(0)

    def _add_dictionary_entry(
        self, result: dict, key_expr: Expr, value_expr: Expr
    ) -> None:
        key = self._evaluate(key_expr)
        check_native_dictionary_key(key)
        if key in result:
            raise ValueError(f"duplicate dictionary key: {key!r}")
        check_dictionary_entry(result, key)
        result[key] = self._evaluate(value_expr)

    def _execute_times(self, stmt: TimesStmt) -> object:
        count = self._evaluate(stmt.count)
        result = None
        for _ in range(int(count)):
            try:
                result = self._execute(stmt.body)
            except _LoopTransfer as transfer:
                result = None
                if transfer.operation == "break":
                    break
        return result

    def _execute_return(self, stmt: ReturnStmt) -> object:
        value = self._evaluate(stmt.value) if stmt.value else None
        raise ReturnException(value)

    def _execute_pour(self, stmt: PourStmt) -> object:
        if self.mode == "pure":
            raise RuntimeError("I/O ('pour') is not allowed in a 'pure' module")
        self._execution_domain.prepare_stdout()
        self._gate_capability("write", "stdout")
        value = self._evaluate(stmt.value)
        self._publish_stdout(value)
        return None  # pour handles its own output — no value propagation

    def _execute_sip(self, stmt: SipStmt) -> object:
        if self.mode == "pure":
            raise RuntimeError("I/O ('sip') is not allowed in a 'pure' module")
        self._gate_capability("read", "stdin")
        value = self._invoke(read_stdin_line, self._execution_domain)
        if isinstance(stmt.target, Identifier):
            self.env.set(stmt.target.name, value)
        return value

    def _make_decision_proof(
        self,
        *,
        source: str,
        context: dict,
        verdict,
        matched_condition: str,
        trace: list,
    ):
        """Build an (unsigned) ``TarlProof`` for a governance decision made
        outside the policy engine — a fail-closed capability denial or a
        design-by-contract verdict. Same certificate shape as a policy proof
        (``rule_index = -1``, no rule), so every governed decision carries a
        proof. Unsigned; see utf/tarl/spec.py:TarlProof for the signing model.
        """
        import hashlib
        from datetime import UTC, datetime

        from utf.tarl.context import (
            ContextResolutionError,
            prepare_context,
            rejected_context_binding,
        )
        from utf.tarl.spec import TarlProof, TarlVerdict

        policy_hash = "sha256:" + hashlib.sha256(source.encode("utf-8")).hexdigest()
        try:
            prepared = prepare_context(context)
        except ContextResolutionError as exc:
            prepared = rejected_context_binding(
                context, conflict_status=exc.conflict_status
            )
            if verdict is TarlVerdict.ALLOW:
                verdict = TarlVerdict.DENY
                matched_condition = str(exc)
                trace = [
                    *trace,
                    {"kind": "fail-closed", "reason": str(exc), "matched": False},
                ]
        context_hash = prepared.canonical_context_hash or prepared.original_context_hash
        return TarlProof(
            policy_hash=policy_hash,
            context_hash=context_hash,
            rule_index=-1,
            matched_condition=matched_condition,
            verdict=verdict,
            evaluated_at=datetime.now(UTC).isoformat(timespec="seconds"),
            trace=trace,
            signature="",
            key_id="",
            original_context_hash=prepared.original_context_hash,
            canonical_context_hash=prepared.canonical_context_hash,
            context_representation_id=prepared.context_representation_id,
            normalization_algorithm_id=prepared.normalization_algorithm_id,
            normalization_version=prepared.normalization_version,
            context_conflict_status=prepared.context_conflict_status,
        )

    def _gate_capability(
        self,
        action: str,
        target: str,
        *,
        path: str | None = None,
        freeze_path: bool = False,
        expected_canonical: str | None = None,
        prepare_guarded_path: Callable[[str], None] | None = None,
        source_integrity: str | None = None,
        publication_dispatch: PublicationDispatch | None = None,
        removal_audit: ExitStack | None = None,
        authorization_checks: list[TaskAuthorization] | None = None,
    ) -> str | None:
        """Require all defining and calling policies before a mediated effect.

        A held-path adapter can supply the name it needs authorized exactly.
        Reads can request selection of one canonical name. When a guard
        applies, prepare its input before final live validation and return
        the selected name. For removal, keep the caller's audit stack open
        until the filesystem operation finishes.
        """
        self._execution_domain.checkpoint()
        frames = _merge_execution_frames(
            (*_EXECUTION_FRAMES.get(), self._execution_frame())
        )
        _check_imported_sources(frames)
        if any(
            frame.effects is not None and (action, target) not in frame.effects
            for frame in frames
        ):
            from utf.tarl.spec import TarlVerdict

            reason = "effect outside declared bound"
            proof = self._make_decision_proof(
                source="<fail-closed: effect bound>",
                context={"action": action, "target": target},
                verdict=TarlVerdict.DENY,
                matched_condition="",
                trace=[{"kind": "effect-bound", "matched": False, "reason": reason}],
            )
            self._last_proof = proof
            raise GovernanceViolation(f"{action} {target}", reason, proof)
        if action != "import" and (
            _PURE_EXECUTION.get() or any(frame.pure for frame in frames)
        ):
            if action == "write":
                target = _native_output_method(target) or target
            raise RuntimeError(
                f"effect '{action}' on '{target}' is not allowed in a 'pure' module"
            )
        owners = []
        representatives: dict[tuple, Interpreter] = {}
        aliases = []
        for frame in frames:
            owner = frame.owner
            if not (frame.governed or owner._governance_is_required()):
                continue
            # Identical policy/authority/guard bindings represent one decision,
            # even when separate interpreters carry those bindings. Different
            # credentials or guards must still authorize independently.
            key = owner._policy_binding_key()
            representative = representatives.get(key)
            if representative is None:
                representatives[key] = owner
                owners.append(owner)
            else:
                aliases.append((owner, representative))
        snapshots = [
            (owner, owner._authorization_snapshot())
            for owner in (*owners, *(alias for alias, _ in aliases))
        ]
        policy_bindings = (
            tuple(
                (runtime, runtime.policy, runtime.policy_revision, runtime._audit_configuration_revision)
                for owner, _ in snapshots if isinstance(runtime := owner.tarl_runtime, TarlRuntime)
            ) if authorization_checks is not None else ()
        )

        def check_live_controls() -> None:
            _check_imported_sources(frames)
            for owner, snapshot in snapshots:
                changed = owner._changed_authorization(snapshot, action, target)
                violation = changed or owner._hardened_precheck(action, target)
                if violation is not None:
                    raise violation

        def check_bindings() -> None:
            _check_imported_sources(frames)
            for owner, snapshot in snapshots:
                violation = owner._changed_authorization(snapshot, action, target)
                if violation is not None:
                    raise violation
            for runtime, policy, revision, audit_revision in policy_bindings:
                if (
                    runtime.policy is not policy or runtime.policy_revision != revision
                    or runtime._audit_configuration_revision != audit_revision
                ):
                    raise GovernanceViolation(
                        f"{action} {target}", "policy or audit configuration changed during authorization",
                    )

        guarded_path = (freeze_path or expected_canonical is not None) and any(
            owner.path_guard is not None for owner, _ in snapshots
        )
        selected_path = expected_canonical
        if selected_path is None and guarded_path and freeze_path and path is not None:
            from utf.tarl.pathguard import canonical_path

            selected_path = canonical_path(path)
        removal_revisions: dict[TarlRuntime, int] = {}
        audited_removal = False
        try:
            if removal_audit is not None and selected_path is not None:
                for owner in owners:
                    runtime = owner.tarl_runtime
                    if (
                        not isinstance(runtime, TarlRuntime)
                        or runtime in removal_revisions
                    ):
                        continue
                    with runtime.hold_audit_configuration() as (revision, archive):
                        removal_revisions[runtime] = revision
                    require_unprotected_audit_destination(
                        archive,
                        selected_path,
                        denial="file removal would remove audit storage",
                    )

            publication_decisions = []
            for owner in owners:
                runtime = owner.tarl_runtime
                if selected_path is not None:
                    proof = owner._gate_capability_local(
                        action,
                        target,
                        path=selected_path,
                        expected_canonical=selected_path,
                        source_integrity=source_integrity,
                    )
                else:
                    proof = owner._gate_capability_local(
                        action, target, path=path, source_integrity=source_integrity
                    )
                if publication_dispatch is not None:
                    publication_decisions.append((runtime, proof))
            if publication_dispatch is not None:
                for runtime, proof in publication_decisions:
                    publication_dispatch.prepare(runtime, proof)
            for owner, representative in aliases:
                owner._last_proof = representative._last_proof
            if (
                guarded_path
                and selected_path is not None
                and prepare_guarded_path is not None
            ):
                self._invoke(prepare_guarded_path, selected_path)
            # Credential and clock checks may call trusted host code.
            check_live_controls()
            if publication_dispatch is not None:
                publication_dispatch.check_authorization_windows()
            check_bindings()
            if removal_audit is not None and selected_path is not None:
                # Acquire shared runtime locks in a consistent order, after
                # callback-capable authorization has finished.
                for runtime in sorted(removal_revisions, key=id):
                    revision, archive = removal_audit.enter_context(
                        runtime.hold_audit_configuration()
                    )
                    if revision != removal_revisions[runtime]:
                        raise GovernanceViolation(
                            f"{action} {target}",
                            "audit configuration changed before file removal",
                        )
                    require_unprotected_audit_destination(
                        archive,
                        selected_path,
                        denial="file removal would remove audit storage",
                    )
                    audited_removal = audited_removal or archive is not None
        except PublicationIntentDenied as error:
            if removal_audit is None:
                raise
            self._last_proof = None
            raise GovernanceViolation(f"{action} {target}", str(error)) from error
        except GovernanceViolation as denied:
            self._last_proof = denied.proof
            raise
        self._execution_domain.checkpoint()
        if authorization_checks is not None:
            authorization_checks.append(TaskAuthorization(check_live_controls, check_bindings))
        return selected_path if guarded_path or audited_removal else None

    def _gate_capability_local(
        self,
        action: str,
        target: str,
        *,
        path: str | None = None,
        expected_canonical: str | None = None,
        source_integrity: str | None = None,
    ) -> TarlProof:
        """Capability gate for sensitive operations (imports, I/O) in governed
        mode. Fail-closed: in governed mode a gated capability is denied unless
        a TARL policy engine + authority are attached AND return ALLOW. With no
        policy engine wired, governed mode cannot authorize the capability, so
        it is denied with a proof — governed mode never implies authority.
        Deny-by-default (no matching rule → DENY) comes from the engine itself.
        Explicit host opt-out is handled by the compound gate above; a source
        header cannot disable an active governance requirement.

        The actual policy evaluation is delegated to a
        :class:`~utf.tarl.broker.CapabilityBroker` so in-language stdlib effects
        and out-of-language adapters share one mediation path (invariant #7,
        "no adapter side doors"). ``path`` (when given) is brokered through the
        path guard so the policy sees the confined canonical filesystem target.
        """
        from utf.tarl.broker import CapabilityDenied
        from utf.tarl.spec import TarlVerdict

        authorization_snapshot = self._authorization_snapshot()
        ctx = {"action": action, "target": str(target), **self._authority_context()}
        # Hardened-mode prerequisites (authenticated authority + Ed25519 proofs)
        # fail closed before any policy is consulted.
        hardened_violation = self._hardened_precheck(action, target)
        if hardened_violation is not None:
            raise hardened_violation
        # Fail-closed: governed but no policy engine/authority to grant it.
        if self.tarl_runtime is None or self.authority is None:
            proof = self._make_decision_proof(
                source="<fail-closed: governed mode without policy engine>",
                context=ctx,
                verdict=TarlVerdict.DENY,
                matched_condition="",
                trace=[
                    {
                        "kind": "fail-closed",
                        "action": action,
                        "target": str(target),
                        "reason": "no policy engine wired to authorize "
                        "capability in governed mode",
                    }
                ],
            )
            self._last_proof = proof
            raise GovernanceViolation(
                f"{action} {target}",
                "fail-closed: governed mode requires a policy engine to "
                "authorize this capability (run with --policy)",
                proof,
            )
        broker = (
            self.make_broker(source_integrity=source_integrity)
            if source_integrity is not None
            and getattr(self.tarl_runtime, "launch_binding", None) is not None
            else self.make_broker()
        )
        try:
            if path is not None and self.path_guard is not None:
                decision = broker.require_path(
                    action, path, expected_canonical=expected_canonical
                )
            else:
                decision = broker.require(action, target)
        except CapabilityDenied as denied:
            proof = denied.decision.proof
            self._last_proof = proof
            raise GovernanceViolation(
                f"{action} {target}",
                denied.decision.reason or f"capability denied ({proof.verdict})",
                proof,
            ) from None
        except (GovernanceViolation, ExecutionError):
            raise
        except Exception as exc:
            # Resource exhaustion / evaluator failure must DENY, never fail open
            # (C037), and must surface as a governance denial that spillage
            # cannot swallow — not a raw exception.
            proof = self._make_decision_proof(
                source="<fail-closed: policy evaluation error>",
                context=ctx,
                verdict=TarlVerdict.DENY,
                matched_condition="",
                trace=[
                    {
                        "kind": "fail-closed",
                        "action": action,
                        "target": str(target),
                        "reason": f"policy evaluation error: {exc}",
                    }
                ],
            )
            self._last_proof = proof
            raise GovernanceViolation(
                f"{action} {target}",
                f"fail-closed: policy evaluation error: {exc}",
                proof,
            ) from exc
        self._last_proof = decision.proof
        changed = self._changed_authorization(authorization_snapshot, action, target)
        if changed is not None:
            raise changed
        return decision.proof

    def _wrap_imported_module_capabilities(
        self, module_path: str, module: object
    ) -> Any:
        """Wrap sensitive stdlib module functions with runtime capability gates.

        Capability actions come from the single-source-of-truth table
        ``SENSITIVE_STDLIB_CAPABILITIES`` in ``module_system`` so every sensitive
        callable carries an explicit ``read``/``write``/``network``/``execute``
        action; the gate routing here only consumes that metadata.
        """
        if module_path.endswith(".thirsty"):
            return module
        validate_stdlib_exports(module_path, module)
        if not isinstance(module, dict):
            raise ImportError("stdlib module must be a dictionary")

        policy = dict(SENSITIVE_STDLIB_CAPABILITIES.get(module_path, {}))

        if module_path == UNFOLD_MODULE:
            module = {
                "unfold": partial(module["unfold"], bind=self._bind_callable),
                "take": partial(module["take"], bind=self._bind_callable),
                "map": partial(module["map"], bind=self._bind_callable, invoke=self._invoke),
                "filter": partial(module["filter"], bind=self._bind_callable, invoke=self._invoke),
            }
        wrapped = {
            name: self._bind_callable(
                function,
                signature=(
                    partial(grapheme_tools.signature, name)
                    if module_path == grapheme_tools.MODULE
                    else None
                ),
            )
            for name, function in module.items()
        }
        for name, action in policy.items():
            fn = module[name]

            # Filesystem targets carry a real path in arg 0 — broker them through
            # the path guard so traversal/symlink escapes fail closed (C042).
            is_fs = module_path == "thirst::fs"
            is_chunk = module_path in {FILE_CHUNKS_MODULE, FILE_LINES_MODULE}

            def guarded(
                *args,
                __fn=fn,
                __name=name,
                __action=action,
                __is_fs=is_fs,
                __is_chunk=is_chunk,
            ):
                if module_path == task_operations.MODULE:
                    return __fn(*args)
                if module_path in {async_dns.MODULE, async_https.MODULE}:
                    if __name == "join":
                        return __fn(*args)

                    def authorize_request(target: str) -> None:
                        self._gate_capability(__action, target)

                    def authorize_observation(target: str) -> TaskAuthorization:
                        checks: list[TaskAuthorization] = []
                        self._gate_capability(__action, target, authorization_checks=checks)
                        return checks[0]

                    return __fn(
                        *args, authorize=authorize_request, bind=self._bind_callable,
                        authorize_observation=authorize_observation,
                    )
                if module_path == https_stream.MODULE:
                    def authorize_stream(target: str) -> None:
                        self._gate_capability(__action, target)

                    return __fn(*args, authorize=authorize_stream, bind=self._bind_callable)
                if module_path == https_tools.MODULE:
                    if __name == "post":
                        request = https_tools.prepare_post(*args)
                    else:
                        request = https_tools.prepare_get(*args)
                    self._gate_capability(__action, request.policy_target)
                    charge_network(operations=1)
                    response = https_tools.dispatch_prepared(
                        request, checkpoint=self._execution_domain.checkpoint
                    )
                    charge_network(input_bytes=https_tools.response_body_size(response))
                    return response
                if module_path in {"thirst::log", "thirst::test"}:
                    if len(args) != 1:
                        raise TypeError("Argument count mismatch")
                    if type(args[0]) is not str:
                        # Authorize the same bounded rendering that the writer emits.
                        message = format_stdout(
                            args, self._execution_domain.check_stdout_size
                        )
                        args = (message[:-1],)
                target_detail = args[0] if args else ""
                if __is_fs or __is_chunk:
                    from utf.thirsty_lang.js_input import file_path_string

                    target_detail = file_path_string(target_detail)
                if module_path == dns_tools.MODULE:
                    if not 1 <= len(args) <= 2:
                        raise TypeError("DNS lookup expects a name and an optional timeout")
                    target_detail = dns_tools.canonical_name(target_detail)
                    if len(args) == 2:
                        dns_tools.checked_timeout(args[1])
                target = f"{module_path}.{__name}"
                if target_detail != "":
                    target = f"{target}:{target_detail}"
                path = (
                    target_detail
                    if __is_fs
                    and isinstance(target_detail, str)
                    and target_detail != ""
                    else None
                )
                if __is_fs and __name in {
                    "read_file",
                    "exists",
                    "list_dir",
                    "write_file",
                }:
                    selected = self._gate_capability(
                        __action, target, path=path, freeze_path=True
                    )
                    if __name == "write_file":
                        return __fn(
                            *args,
                            confined_path=selected,
                            before_write=self._execution_domain.checkpoint,
                            reserve_bytes=self._execution_domain.reserve_file_output,
                        )
                    if selected is None:
                        return __fn(*args)
                    return __fn(*args, confined_path=selected)

                if __is_chunk or (__is_fs and __name == "read_bytes"):

                    def authorize_input(filename: str) -> None:
                        self._gate_capability(
                            __action, target, expected_canonical=filename
                        )

                    if module_path == FILE_LINES_MODULE:
                        return __fn(*args, authorize_path=authorize_input, bind=self._bind_callable)
                    payload = __fn(*args, authorize_path=authorize_input)
                    self._execution_domain.checkpoint()
                    return payload

                if __is_fs and __name in {"write_file_atomic", "write_bytes_atomic"}:

                    def authorize_output(destination: str) -> None:
                        self._gate_capability(
                            __action, target, expected_canonical=destination
                        )

                    @contextmanager
                    def publish_output(destination: str):
                        with PublicationDispatch(destination=destination) as dispatch:
                            try:
                                self._gate_capability(
                                    __action,
                                    target,
                                    expected_canonical=destination,
                                    publication_dispatch=dispatch,
                                )
                            except PublicationIntentDenied as error:
                                raise GovernanceViolation(
                                    f"{__action} {target}", str(error)
                                ) from error

                            def apply_publication(apply: Callable[[], None]) -> None:
                                self._execution_domain.checkpoint()
                                dispatch.publish(apply)

                            yield apply_publication

                    return __fn(
                        *args,
                        authorize_path=authorize_output,
                        publication=publish_output,
                        reserve_bytes=self._execution_domain.reserve_file_output,
                    )
                if __is_fs and __name == "mkdir":
                    from utf.thirsty_lang.file_output import missing_directories

                    missing: tuple[Path, ...] = ()

                    def prepare_creation(destination: str) -> None:
                        nonlocal missing
                        missing = missing_directories(destination)
                        # The outer gate already admitted the final name.
                        for parent in missing[:-1]:
                            self._gate_capability(
                                __action, target, expected_canonical=str(parent)
                            )

                    selected = self._gate_capability(
                        __action,
                        target,
                        path=path,
                        freeze_path=True,
                        prepare_guarded_path=prepare_creation,
                    )
                    if selected is not None:
                        return __fn(
                            *args,
                            confined_path=selected,
                            missing=missing,
                            checkpoint=self._execution_domain.checkpoint,
                        )
                    return __fn(*args)
                if __is_fs and __name == "remove":
                    # Removal addresses the directory entry itself. Authorize
                    # this absolute spelling without following an alias. Preserve
                    # a trailing slash for callers using the legacy adapter.
                    drive, relative_name = os.path.splitdrive(target_detail)
                    if Path(target_detail).is_absolute():
                        fixed_name = target_detail
                    elif drive and not relative_name.startswith(("/", "\\")):
                        fixed_name = os.path.join(
                            os.path.abspath(drive + "."), relative_name
                        )
                    else:
                        fixed_name = os.path.join(os.getcwd(), target_detail)
                    destination = str(Path(fixed_name))
                    with ExitStack() as audit:
                        selected = self._gate_capability(
                            __action,
                            target,
                            expected_canonical=destination,
                            removal_audit=audit,
                        )
                        if selected is not None:
                            return __fn(
                                *args,
                                confined_path=selected,
                                checkpoint=self._execution_domain.checkpoint,
                            )
                        return __fn(fixed_name, *args[1:])
                self._gate_capability(__action, target, path=path)
                if module_path == dns_tools.MODULE:
                    charge_network(operations=1)
                    addresses = __fn(*args, checkpoint=self._execution_domain.checkpoint)
                    charge_network(input_bytes=sum(len(address) for address in addresses))
                    return addresses
                if module_path in {"thirst::log", "thirst::test"}:
                    return __fn(
                        *args,
                        _emit=lambda line: self._publish_stdout(line, target=target),
                    )
                return __fn(*args)

            signature = (
                TaskJoinType if module_path == task_operations.MODULE and name == "join" else None
            )
            wrapped[name] = self._bind_callable(guarded, signature=signature)
        return wrapped

    def _import_thirsty_file(
        self, path: str, *, package: bool = False
    ) -> _SourceNamespace:
        """Import a ``.thirsty`` source file under the caller's governance.

        Run source on a child interpreter sharing live caller restrictions and
        all active execution frames. Module headers select semantics while
        inherited governance, pure, and strict requirements remain in force, so

          * top-level gated effects (e.g. ``pour``) hit the capability gate
            during import, and
          * the returned function closures gate when invoked from governed code.

        Returns the imported module's new top-level bindings as a dict (the same
        shape stdlib modules use). File execution deliberately bypasses the
        global ``ModuleCache`` to avoid reusing closures under another binding.
        """
        with self._execution_domain.importing_source() as budget:
            return self._load_thirsty_file(path, budget, package=package)

    def _load_thirsty_file(
        self, path: str, budget: SourceImportBudget, *, package: bool = False
    ) -> _SourceNamespace:
        from utf.thirsty_lang.checker import check_ast
        from utf.thirsty_lang.lexer import Lexer
        from utf.thirsty_lang.module_system import read_guarded_source
        from utf.thirsty_lang.parser import Parser

        source_path = Path(path)
        if not source_path.is_absolute():
            source_path = Path(self.source_directory) / source_path
        bindings = self._import_bindings()
        locks = self._active_import_locks(bindings)
        requester = self._import_stack[-1] if self._import_stack else None
        if not package:
            source_path = source_path.resolve()
            for locked in locks:
                if type(locked) is LockedImports:
                    locked.check_source_route(requester, source_path)
        name = str(source_path)
        cyclic = source_path in self._import_stack
        expected_digest = None

        def check_inventory(_destination: str) -> None:
            nonlocal expected_digest
            for locked in self._active_import_locks():
                lookup = getattr(locked, "source_integrity", None)
                if not callable(lookup):
                    raise ImportError(
                        "A guarded source lock must expose source_integrity"
                    )
                digest = self._invoke(lookup, source_path)
                if type(digest) is not str or not digest:
                    raise ImportError(
                        "A guarded source lock returned an invalid digest"
                    )
                if expected_digest is not None and expected_digest != digest:
                    raise ImportError("active import locks disagree about source bytes")
                expected_digest = digest

        if package:
            if not locks:
                raise ImportError("Package imports require a verified registry lock")
            check_inventory(name)
        guarded_name = self._gate_capability(
            "import",
            name,
            expected_canonical=name,
            prepare_guarded_path=None if cyclic else check_inventory,
        )
        if cyclic:
            raise ImportError(f"Cyclic file import: {source_path}")
        if guarded_name is not None or package:
            source = self._invoke(
                read_guarded_source, source_path, expected_digest, budget=budget
            )
        else:
            if not source_path.is_file():
                raise ImportError(f"File not found: {path}")
            if locks:
                checked_sources = []
                for locked in locks:
                    if type(locked) is LockedImports:
                        captured = self._invoke(
                            locked.read_source, source_path, budget=budget
                        )
                    else:
                        # Existing trusted embedding adapters own their reads.
                        # Charge their returned source before guest analysis.
                        captured = self._invoke(locked.read_source, source_path)
                        budget.charge(check_source_text(captured))
                    checked_sources.append(captured)
                source = checked_sources[0]
                if any(candidate != source for candidate in checked_sources[1:]):
                    raise ImportError("active import locks disagree about source bytes")
            else:
                source = self._invoke(read_source_text, source_path, budget=budget)
        # Bind this read before parsing and any further authorization callbacks.
        origin = _ImportedSource.capture(source_path, bindings)
        if (
            (guarded_name is not None or package)
            and origin.identity is not None
            and expected_digest != origin.identity.digest
        ):
            raise GovernanceViolation(name, "source lock changed during import")
        lexer = Lexer(source)
        tokens = lexer.lex()
        if lexer.errors:
            raise ImportError(f"Failed to import '{path}': {lexer.errors[0]}")
        parser = Parser(tokens)
        ast = parser.parse()
        if parser.errors:
            raise ImportError(f"Failed to import '{path}': {parser.errors[0]}")
        diagnostics = check_ast(ast, mode=self.mode)
        if diagnostics:
            raise ImportError(diagnostics[0].format())

        # The initial authorization protects the read. Only the second
        # decision can name the source we captured and checked.
        frames = (*_EXECUTION_FRAMES.get(), self._execution_frame())
        if any(
            getattr(frame.owner.tarl_runtime, "launch_binding", None) is not None
            for frame in frames
        ):
            from utf.thirsty_lang.package_manager import content_integrity

            self._gate_capability(
                "import",
                name,
                expected_canonical=name,
                source_integrity=content_integrity(source.encode("utf-8")),
            )

        child = Interpreter(
            self.opt_level,
            self.debug_mode,
            allow_ungoverned=self._allow_ungoverned,
            debugger=self._debugger,
        )
        child._execution_domain.close()
        child._execution_domain = self._execution_domain
        child._restrictions = self._restrictions
        child._imported_source = origin
        child.source_directory = source_path.parent
        child._import_stack = (*self._import_stack, source_path)
        child._diagnostic_paths = (*self._diagnostic_paths, source_path)
        baseline = set(child.env.vars)  # builtins to exclude from the module
        # The active caller frame retains its restrictions while the child's
        # declared pure/strict semantics can strengthen them.
        child.interpret(ast, mode=self.mode)
        exports = {
            name: value
            for name, value in child.env.vars.items()
            if name not in baseline
        }
        fountains = frozenset(
            name for name in exports if child.env.source_origin(name) == "fountain"
        )
        return _SourceNamespace(MappingProxyType(exports), fountains)

    def _import_package(self, name: str) -> _SourceNamespace:
        locks = self._active_import_locks()
        if not locks:
            raise ImportError("Package imports require a verified registry lock")
        requester = self._import_stack[-1] if self._import_stack else None
        choices = set()
        for locked in locks:
            if type(locked) is not LockedImports:
                raise ImportError("Package imports require a verified registry lock")
            choices.add(locked.package_source(requester, name))
        if len(choices) != 1:
            raise ImportError("Active import locks disagree about the package source")
        return self._import_thirsty_file(str(choices.pop()), package=True)

    def _execute_import(self, stmt: ImportStmt) -> object:
        from utf.thirsty_lang.package_catalog import PREFIX

        try:
            module: object
            if stmt.module_path.startswith(PREFIX):
                if stmt.alias is None:
                    raise ImportError("Package imports require an explicit alias")
                module = self._import_package(stmt.module_path)
            elif stmt.module_path.endswith(".thirsty"):
                module = self._import_thirsty_file(stmt.module_path)
            else:
                self._gate_capability("import", stmt.module_path)
                for locked in self._active_import_locks():
                    self._invoke(locked.verify_stdlib, stmt.module_path)
                module = self._invoke(resolve_import, stmt.module_path)
            if not isinstance(module, _SourceNamespace):
                module = self._wrap_imported_module_capabilities(
                    stmt.module_path, module
                )
            alias = stmt.alias or stmt.module_path
            self.env.define(
                alias,
                module,
                source_origin="namespace"
                if isinstance(module, _SourceNamespace)
                else None,
            )
            return module
        except (GovernanceViolation, ExecutionError):
            # A denied effect during imported-module execution is a governance
            # decision, not an import error — it must propagate, never be
            # swallowed into a SpillageException that handlers could catch.
            raise
        except Exception as e:
            raise ImportError(f"Failed to import '{stmt.module_path}': {e}") from e

    @staticmethod
    def _require_call_arity(name: str, expected: int, got: int) -> None:
        if expected != got:
            raise TypeError(f"'{name}' expects {expected} arguments, got {got}")

    @staticmethod
    def _require_parameter_bindings(name, params, *, bound_receiver=False):
        """Reject ambiguous bindings before a callable changes its environment."""
        seen = set()
        for parameter, _ in params:
            if parameter in seen:
                raise TypeError(f"duplicate parameter '{parameter}' in '{name}'")
            seen.add(parameter)
        remaining = params
        if bound_receiver and params and params[0][0] in ("self", "this"):
            remaining = params[1:]
        if bound_receiver and any(parameter == "this" for parameter, _ in remaining):
            raise TypeError(
                f"parameter 'this' conflicts with bound receiver in '{name}'"
            )

    @staticmethod
    def _annotation_leaf(
        name: str, environment: Environment, *, require_initialized: bool = False
    ) -> Type | None:
        binding = environment.annotation_binding(
            name, require_initialized=require_initialized
        )
        imported_member = environment.source_origin(name) == "member"
        layout = Interpreter._enum_layout(binding)
        if layout is not None:
            return EnumType(layout.name, declaration_id=layout)
        interface = Interpreter._interface_type(binding)
        if interface is not None:
            return interface
        fountain = Interpreter._fountain_type(binding)
        if fountain is not None and not imported_member:
            return fountain
        declaration = getattr(binding, "_thirsty_struct_declaration", None)
        if isinstance(declaration, StructDecl):
            return StructType(declaration.name, declaration_id=declaration)
        if isinstance(binding, type) and issubclass(binding, Enum):
            return EnumType(binding.__name__, declaration_id=binding)
        builtin = TYPE_NAME_MAP.get(name.capitalize())
        if builtin is not None:
            return builtin()
        if imported_member:
            if fountain is not None:
                raise TypeError(
                    f"'{name}' does not name an immutable imported fountain"
                )
            raise TypeError(f"'{name}' does not name an imported nominal type")
        return None

    @staticmethod
    def _container_type(
        annotation: str | None,
        environment: Environment,
        *,
        check_scalars=False,
        record_field=False,
        require_initialized=False,
    ) -> Type | None:
        if not annotation:
            return None
        base, opening, _ = annotation.partition("[")
        base = base.strip()
        root_alias = environment.type_alias(base) is not None
        base = base.lower()
        containers = (
            "reservoir",
            "dict",
            "quenched",
            "result",
            "tuple",
            "set",
            "unfold",
            "task",
            "callable",
        )
        container = base in containers
        imported_member = environment.source_origin(annotation) == "member"
        if opening and not (container or root_alias):
            return None
        if not (
            root_alias
            or container
            or base in ("bytes", "decimal", "range")
            or check_scalars
            or imported_member
        ):
            binding = environment.annotation_binding(annotation, contract_only=True)
            layout = Interpreter._enum_layout(binding)
            if layout is not None:
                return EnumType(layout.name, declaration_id=layout)
            return Interpreter._interface_type(binding) or Interpreter._fountain_type(
                binding
            )
        if len(annotation) > 4096 or annotation.count("[") > 64:
            raise TypeError("mutable contract annotation limit exceeded")

        try:
            descriptor = type_from_name(
                annotation,
                lambda name: Interpreter._annotation_leaf(
                    name, environment, require_initialized=require_initialized
                ),
                require_known=True,
                resolve_alias=environment.type_alias,
            )
        except ValueError as exc:
            raise TypeError(f"Cannot resolve runtime annotation: {exc}") from exc
        if isinstance(descriptor, GenericType):
            return descriptor if descriptor.base_type.lower() in containers else None
        if (
            check_scalars
            or (root_alias and record_field)
            or isinstance(
                descriptor,
                (
                    BytesType,
                    DecimalType,
                    RangeType,
                    FunctionType,
                    InterfaceType,
                    FountainType,
                ),
            )
            or (
                isinstance(descriptor, EnumType)
                and isinstance(descriptor.declaration_id, EnumLayout)
            )
        ):
            return descriptor
        return None

    @staticmethod
    def _fountain_type(binding: object) -> FountainType | None:
        declaration = (
            vars(binding).get("_thirsty_fountain_declaration")
            if type(binding) is PythonFunction
            else binding
        )
        if isinstance(declaration, ClassDecl):
            return FountainType(declaration.name, declaration)
        return None

    @staticmethod
    def _interface_type(binding: object) -> InterfaceType | None:
        if type(binding) is PythonFunction:
            descriptor = vars(binding).get("_thirsty_interface_type")
            if isinstance(descriptor, InterfaceType):
                return descriptor
        return None

    @staticmethod
    def _enum_layout(binding: object) -> EnumLayout | None:
        if type(binding) is PythonFunction:
            layout = vars(binding).get("_thirsty_enum_layout")
            if isinstance(layout, EnumLayout):
                return layout
        return None

    def _callable_signature(self, params, return_type, environment, required):
        def describe(annotation):
            return (
                self._container_type(annotation, environment, check_scalars=True)
                or AnyType()
            )

        return FunctionType(
            [describe(annotation) for _, annotation in params],
            return_type if isinstance(return_type, Type) else describe(return_type),
            required=required,
        )

    def _accept_container(self, value, annotation, environment, *, check_scalars=False):
        expected = self._container_type(
            annotation, environment, check_scalars=check_scalars
        )
        if expected is not None:
            self._restrictions.mutable_contracts.bind(((value, expected),))
        return value

    def _accept_arguments(
        self, params, args, environment, *, record_fields=False, check_scalars=False
    ):
        bindings = []
        labels = []
        for (name, annotation), value in zip(params, args, strict=True):
            expected = self._container_type(
                annotation,
                environment,
                check_scalars=check_scalars,
                record_field=record_fields,
            )
            if expected is not None:
                bindings.append((value, expected))
                labels.append(name)
            elif (
                record_fields
                and annotation
                and not self._matches_field_type(value, annotation, environment)
            ):
                raise TypeError(f"field '{name}' requires {annotation}")
        if bindings:
            self._restrictions.mutable_contracts.bind(
                bindings, labels=labels if record_fields else None
            )

    def _complete_arguments(
        self,
        name,
        params,
        defaults,
        args,
        defining_env,
        receiver=None,
        *,
        unavailable=(),
    ):
        if not defaults:
            self._require_call_arity(name, len(params), len(args))
            return args
        required = len(params) - len(defaults)
        if required < 0:
            raise TypeError("A receiver cannot have a parameter default")
        if not required <= len(args) <= len(params):
            raise TypeError(
                f"'{name}' expects {required} to {len(params)} arguments, got {len(args)}"
            )
        values = list(args) + [_OMITTED_ARGUMENT] * (len(params) - len(args))
        for name, value in zip(
            (param[0] for param in params[:required]), values[:required], strict=True
        ):
            if value is _OMITTED_ARGUMENT:
                raise TypeError(f"Missing required argument '{name}'")
        if all(value is not _OMITTED_ARGUMENT for value in values):
            return values
        validate_defaults(defaults, len(params), unavailable=unavailable)
        previous = self.env
        self.env = defining_env.enter_scope()
        try:
            if receiver is not None:
                receiver_name, instance = receiver
                self.env.define("this", instance, is_mut=False)
                if receiver_name and receiver_name != "this":
                    self.env.define(receiver_name, instance, is_mut=False)
            with _execution_scope((self._execution_frame(frozenset()),)):
                for index, (parameter, _) in enumerate(params):
                    if values[index] is _OMITTED_ARGUMENT:
                        values[index] = self._evaluate(defaults[index - required])
                    self.env.define(parameter, values[index], is_mut=False)
        finally:
            self.env = previous
        return values

    def _make_generator_value(
        self,
        body: Stmt,
        defining_env: Environment,
        bindings: dict[str, object],
        suspensions: set[int],
        return_type: str | None,
    ) -> object:
        from utf.thirsty_lang.generator_execution import generator_body

        def start(check):
            scope = defining_env.enter_scope()
            for name, value in bindings.items():
                scope.define(name, value, is_mut=False)
            open_body = partial(generator_body, self, body, scope, suspensions)
            return GeneratorCursor(open_body, self._bind_callable, check)

        open_cursor = self._bind_callable(start)
        return self._accept_container(
            UnfoldValue(open_cursor), return_type, defining_env, check_scalars=True
        )

    def _make_closure(
        self,
        params,
        body,
        name="<lambda>",
        return_type=None,
        *,
        effects=None,
        defaults=(),
        suspensions: set[int] | None = None,
    ):
        # Capture the defining environment so the function closes over its
        # lexical scope (enclosing locals), rather than over whatever scope
        # happens to be active at call time.
        def_env = self.env

        def fn(*args):
            self._require_parameter_bindings(name, params)
            args = self._complete_arguments(name, params, defaults, args, def_env)
            self._accept_arguments(params, args, def_env, check_scalars=True)
            if suspensions is not None:
                bindings = {
                    pname: value for (pname, _), value in zip(params, args, strict=True)
                }
                return self._make_generator_value(
                    body, def_env, bindings, suspensions, return_type
                )
            old_env = self.env
            self.env = def_env.enter_scope()
            for (pname, _), val in zip(params, args, strict=True):
                self.env.define(pname, val, is_mut=False)
            result = None
            try:
                result = self._execute(body)
            except ReturnException as e:
                result = e.value
            finally:
                self.env = old_env
            return self._accept_container(
                result, return_type, def_env, check_scalars=True
            )

        return self._bind_callable(
            fn,
            effects=checked_effects(effects),
            parameters=tuple(name for name, _ in params),
            required=len(params) - len(defaults),
            signature=partial(
                self._callable_signature,
                params,
                return_type,
                def_env,
                len(params) - len(defaults),
            ),
        )

    def _execute_function_decl(self, stmt: FunctionDecl) -> object:
        suspensions = None
        if isinstance(stmt, GeneratorDecl):
            from utf.thirsty_lang.generator_support import generator_paths

            suspensions = generator_paths(stmt.body)
        fn = self._make_closure(
            stmt.params,
            stmt.body,
            stmt.name,
            stmt.return_type,
            effects=stmt.effects,
            defaults=stmt.defaults,
            suspensions=suspensions,
        )
        self.env.define(stmt.name, fn, is_mut=False)
        return fn

    def _execute_class_decl(self, stmt: ClassDecl) -> object:
        if isinstance(stmt, IterableFountainDecl):
            from utf.thirsty_lang.iteration_protocol import require_iterator_method

            require_iterator_method(stmt)
        declaration_env = self.env
        field_names = tuple(field[0] for field in stmt.fields)
        if len(set(field_names)) != len(field_names):
            raise TypeError("Duplicate fountain field")
        initializers = [method for method in stmt.methods if method.name == "init"]
        if any(isinstance(method, GeneratorDecl) for method in initializers):
            raise TypeError("A fountain initializer cannot be a generator")
        native_identity = self._restrictions.native_values.register(
            stmt, "fountain", stmt.name, field_names
        )

        def constructor(*args):
            if not initializers:
                self._require_call_arity(stmt.name, 0, len(args))
            completed = []
            for method in initializers:
                self._require_parameter_bindings(
                    method.name, method.params, bound_receiver=True
                )
                params = method.params
                unavailable: tuple[str, ...] = ("this",)
                if params and params[0][0] in ("self", "this"):
                    unavailable += (params[0][0],)
                    params = params[1:]
                actual = self._complete_arguments(
                    stmt.name,
                    params,
                    method.defaults,
                    args,
                    declaration_env,
                    unavailable=unavailable,
                )
                completed.append((method, params, actual))
            # Validate the whole constructor call before field initializers run.
            self._accept_arguments(
                (param for _, params, _ in completed for param in params),
                (value for _, _, actual in completed for value in actual),
                declaration_env,
                check_scalars=True,
            )
            instance = FountainInstance(stmt, declaration_env)
            instance.native_identity = native_identity
            instance.execution_frames = _merge_execution_frames(
                (*_EXECUTION_FRAMES.get(), self._execution_frame())
            )
            instance.interpreter = self
            old_env = self.env
            self.env = declaration_env.enter_scope()
            self.env.define("this", instance, is_mut=False)
            try:
                # Apply field default initializers before running init.
                for field_spec in stmt.fields:
                    default_expr = field_spec[2] if len(field_spec) > 2 else None
                    if default_expr is not None:
                        instance.set_field(field_spec[0], self._evaluate(default_expr))
                for method, _, actual in completed:
                    self._call_user_fn(method, list(actual), this_obj=instance)
            finally:
                self.env = old_env
            return instance

        parameters = None
        required = None
        signature = None
        if len(initializers) <= 1:
            params = initializers[0].params if initializers else []
            parameters = self._receiver_parameters(params)
            required = len(parameters) - (
                len(initializers[0].defaults) if initializers else 0
            )
            explicit = params[len(params) - len(parameters) :]
            signature = partial(
                self._callable_signature, explicit, None, declaration_env, required
            )
        bound = self._bind_callable(
            constructor, parameters=parameters, required=required, signature=signature
        )
        vars(bound)["_thirsty_fountain_declaration"] = stmt
        self.env.define(stmt.name, bound, source_origin="fountain")
        self.env.pending_nominals.pop(stmt.name, None)
        return bound

    def _execute_payload_enum(self, stmt: EnumDecl) -> object:
        environment = self.env
        fields = {
            variant: tuple(name for name, _ in stmt.payloads.get(variant, ()))
            for variant in stmt.variants
        }
        layout = EnumLayout(stmt.name, MappingProxyType(fields))
        identity = self._restrictions.native_values.register(
            layout, "enum_payload", stmt.name
        )
        descriptor = EnumType(stmt.name, declaration_id=layout)
        members: dict[str, object] = {}

        def make_variant(variant, params):
            self._require_parameter_bindings(variant, params)

            def create(*args):
                self._require_call_arity(variant, len(params), len(args))
                self._accept_arguments(params, args, environment, check_scalars=True)
                return EnumValue(layout, variant, args, identity)

            return self._bind_callable(
                create,
                parameters=fields[variant],
                signature=partial(
                    self._callable_signature,
                    params,
                    descriptor,
                    environment,
                    len(params),
                ),
            )

        def lookup(value):
            if type(value) is EnumValue and value.layout is layout:
                return value
            member = members.get(value) if type(value) is str else None
            if type(member) is not EnumValue:
                raise TypeError(
                    f"'{stmt.name}' requires a named payload variant constructor"
                )
            return member

        for variant in stmt.variants:
            self._execution_domain.checkpoint(step=True)
            params = stmt.payloads.get(variant)
            members[variant] = (
                make_variant(variant, params)
                if params
                else EnumValue(layout, variant, (), identity)
            )
        constructor = self._bind_callable(
            lookup, signature=lambda: FunctionType([StringType()], descriptor)
        )
        constructor.__dict__["_thirsty_enum_layout"] = layout
        constructor.__dict__["_thirsty_enum_members"] = MappingProxyType(members)
        self.env.define(stmt.name, constructor, is_mut=False)
        self.env.pending_nominals.pop(stmt.name, None)
        return constructor

    def _execute_struct_decl(self, stmt: StructDecl) -> object:
        declaration_env = self.env
        names = [name for name, _ in stmt.fields]
        if len(names) != len(set(names)):
            raise TypeError(f"duplicate field in struct '{stmt.name}'")
        native_identity = self._restrictions.native_values.register(
            stmt, "struct", stmt.name, tuple(names)
        )

        def constructor(*args):
            if len(args) != len(stmt.fields):
                raise TypeError(
                    f"'{stmt.name}' expects {len(stmt.fields)} fields, got {len(args)}"
                )
            instance = StructInstance(stmt, {}, declaration_env)
            instance.native_identity = native_identity
            self._accept_arguments(
                stmt.fields, args, declaration_env, record_fields=True
            )
            instance.fields.update(zip(names, args, strict=True))
            return instance

        constructor._thirsty_struct_declaration = stmt  # type: ignore[attr-defined]
        bound = self._bind_callable(
            constructor,
            parameters=tuple(names),
            signature=partial(
                self._callable_signature,
                stmt.fields,
                StructType(stmt.name, declaration_id=stmt),
                declaration_env,
                len(names),
            ),
        )
        self.env.define(stmt.name, bound, is_mut=False)
        self.env.pending_nominals.pop(stmt.name, None)
        return bound

    def _execute_interface_decl(self, stmt: InterfaceDecl):
        if self.env.parent is not None:
            raise TypeError("Interface declarations require module scope")
        environment = self.env
        names = tuple(name for name, _, _ in stmt.methods)
        if not names or len(names) != len(set(names)):
            raise TypeError("An interface requires distinct method declarations")
        for name, params, _ in stmt.methods:
            self._require_parameter_bindings(name, params)

        descriptor = InterfaceType(stmt.name, declaration_id=object())

        def describe():
            return FunctionType(
                [
                    self._callable_signature(params, result, environment, len(params))
                    for _, params, result in stmt.methods
                ],
                descriptor,
            )

        def wrap(implementation, name, params, contract):
            def dispatch(*args):
                self._require_call_arity(name, len(params), len(args))
                contracts = self._restrictions.mutable_contracts
                contracts.bind(zip(args, contract.param_types, strict=True))
                result = self._invoke(implementation, *args)
                contracts.bind(((result, contract.return_type),))
                return result

            return self._bind_callable(
                dispatch,
                parameters=tuple(parameter for parameter, _ in params),
                signature=lambda: contract,
            )

        def construct(*args):
            self._require_call_arity(stmt.name, len(names), len(args))
            signatures = describe().param_types
            self._restrictions.mutable_contracts.bind(
                zip(args, signatures, strict=True)
            )
            methods = {}
            for (name, params, _), implementation, signature in zip(
                stmt.methods, args, signatures, strict=True
            ):
                self._execution_domain.checkpoint(step=True)
                methods[name] = wrap(implementation, name, params, signature)
            return InterfaceInstance(descriptor, MappingProxyType(methods))

        bound = self._bind_callable(construct, parameters=names, signature=describe)
        bound.__dict__["_thirsty_interface_type"] = descriptor
        self.env.define(stmt.name, bound, is_mut=False)
        self.env.pending_nominals.pop(stmt.name, None)
        return bound

    def _set_struct_field(self, instance: StructInstance, name: str, value: Any):
        declared = dict(instance.declaration.fields)
        if name not in declared:
            raise NameError(f"'{instance.declaration.name}' has no field '{name}'")
        self._accept_arguments(
            ((name, declared[name]),),
            (value,),
            instance.type_environment,
            record_fields=True,
        )
        instance.fields[name] = value

    def _matches_field_type(
        self, value: Any, annotation: str, environment: Environment
    ) -> bool:
        """Validate scalar record fields in their declaration environment."""
        # Resolve nominal declarations in the same lexical order as the
        # checker, including an explicitly shadowed primitive type name.
        binding = environment.annotation_binding(annotation)
        declaration = getattr(binding, "_thirsty_struct_declaration", None)
        if isinstance(declaration, StructDecl):
            return (
                isinstance(value, StructInstance) and value.declaration is declaration
            )
        if isinstance(binding, type) and issubclass(binding, Enum):
            return isinstance(value, binding)
        primitive_types = {
            "int": lambda v: type(v) is int,
            "float": lambda v: type(v) in (int, float),
            "bool": lambda v: type(v) is bool,
            "string": lambda v: isinstance(v, str),
            "void": lambda v: v is None,
            "any": lambda v: True,
        }
        primitive = primitive_types.get(annotation.lower())
        if primitive is not None:
            return primitive(value)
        return False

    def _execute_spillage(self, stmt: SpillageStmt) -> object:
        try:
            return self._execute(stmt.body)
        except (ReturnException, _LoopTransfer, GovernanceViolation, ExecutionError):
            # Control flow (return) and governance denials are not errors —
            # they must propagate, never be caught by spillage handlers.
            raise
        except SpillageException as exc:
            for error_var, handler in stmt.handlers:
                return self._run_spillage_handler(error_var, exc.value, handler)
            raise
        except Exception as exc:
            for error_var, handler in stmt.handlers:
                return self._run_spillage_handler(error_var, exc, handler)
            raise

    def _run_spillage_handler(self, error_var, err_value, handler) -> object:
        """Run a spillage error handler, binding the thrown value to the
        handler's optional name (``error (name) { ... }``)."""
        if error_var is None:
            return self._execute(handler)
        old_env = self.env
        self.env = self.env.enter_scope()
        self.env.define(error_var, err_value, is_mut=False)
        try:
            return self._execute(handler)
        finally:
            self.env = old_env

    def _execute_cleanup(self, stmt: CleanupStmt) -> object:
        terminal = False
        try:
            return self._execute(stmt.body)
        except (GovernanceViolation, ExecutionError):
            terminal = True
            raise
        finally:
            # A guest finalizer may return or throw. Never give it a chance
            # to replace the denial or stop, or to start another effect.
            if not terminal:
                self._execute(stmt.finalizer)

    def _execute_throw(self, stmt: ThrowStmt) -> object:
        value = self._evaluate(stmt.value)
        raise SpillageException(value)

    def _execute_stdout_shield(self, block: SecurityBlock, run) -> None:
        from utf.thirsty_lang.shield import ShieldDenied
        from utf.thirsty_lang.shield_profile import checked_body, public_record

        body = checked_body(block)

        def authorize(action="write", target="stdout", path=None):
            if self._verified_authority is not run.authority:
                raise ShieldDenied("shield holder does not match interpreter authority")
            self._gate_capability(action, target, path=path, expected_canonical=path)

        previous = self.env
        self.env = previous.enter_scope()
        try:
            for stmt in body.statements:
                if isinstance(stmt, VariableDecl) and id(stmt) not in body.file_reads:
                    self._execute(stmt)
                    continue
                self._execution_domain.checkpoint(step=True)
                if id(stmt) in body.file_reads:
                    if run is None:
                        raise ShieldDenied(
                            "shield file capture requires a supervised run"
                        )
                    run.capture_file(
                        body.file_reads[id(stmt)],
                        lambda target, path: authorize("read", target, path),
                    )
                elif isinstance(stmt, PourStmt):
                    if run is None:
                        raise ShieldDenied("shield stdout requires a signed grant")
                    run.check(public_record(stmt), authorize)
                    run.dispatch(self._evaluate(stmt.value), authorize)
                elif id(stmt) in body.releases:
                    if run is None:
                        raise ShieldDenied("shield release requires a supervised run")
                    binding, recipient = body.releases[id(stmt)]
                    run.release(
                        binding, recipient, lambda target: authorize("release", target)
                    )
                elif id(stmt) in body.file_releases:
                    if run is None:
                        raise ShieldDenied(
                            "shield file release requires a supervised run"
                        )
                    binding, recipient = body.file_releases[id(stmt)]
                    run.release_file(
                        binding, recipient, lambda target: authorize("release", target)
                    )
                elif id(stmt) in body.reports:
                    if run is None:
                        raise ShieldDenied("shield report requires a supervised run")
                    run.report(
                        body.reports[id(stmt)],
                        lambda target: authorize("report", target),
                    )
                elif run is not None:
                    # The shared profile admits only the holder's surrender() here.
                    run.surrender()
                self._execution_domain.checkpoint()
        finally:
            self.env = previous

    def _execute_security_block(self, stmt: SecurityBlock) -> object:
        raise NotImplementedError(
            f"security block '{stmt.block_type}' has no enforcement implementation"
        )

    def _execute_cascade(self, stmt: CascadeCall) -> object:
        """cascade <call> — async call with await: runs on the pool and
        resolves to the call's value (not a Future)."""
        if isinstance(stmt.expr, CallExpr):
            callee = self._evaluate(stmt.expr.callee)
            args = [self._evaluate(a) for a in stmt.expr.args]
            if callable(callee):
                ordered = self._order_call(callee, args, stmt.expr.arg_names)
                return self._execution_domain.cascade(callee, *ordered)
            # Callee and arguments have already been evaluated in source order.
            # Falling through would evaluate them a second time before failing.
            raise TypeError(f"Cannot call non-callable: {callee}")
        return self._evaluate(stmt.expr)

    def _execute_morph(self, stmt: MorphDef) -> object:
        declaration_env = self.env

        def transform(*args):
            self._require_parameter_bindings(stmt.name, stmt.params)
            args = self._complete_arguments(
                stmt.name, stmt.params, stmt.defaults, args, declaration_env
            )
            self._accept_arguments(
                stmt.params, args, declaration_env, check_scalars=True
            )
            old_env = self.env
            self.env = declaration_env.enter_scope()
            for (pname, _), val in zip(stmt.params, args, strict=True):
                self.env.define(pname, val, is_mut=False)
            result = None
            try:
                result = self._execute(stmt.body)
            except ReturnException as e:
                result = e.value
            finally:
                self.env = old_env
            return result

        bound = self._bind_callable(
            transform,
            parameters=tuple(name for name, _ in stmt.params),
            required=len(stmt.params) - len(stmt.defaults),
            signature=partial(
                self._callable_signature,
                stmt.params,
                None,
                declaration_env,
                len(stmt.params) - len(stmt.defaults),
            ),
        )
        self.env.define(stmt.name, bound, is_mut=False)
        return bound

    def _execute_shadow_thirst(self, stmt: ShadowThirstMutation) -> object:
        if stmt.canonical_block:
            return self._execute(stmt.canonical_block)
        return None

    def attach_tarl(self, runtime) -> "Interpreter":
        """Wire a TARL policy engine for governed-function routing.

        ``runtime`` is a ``utf.tarl.runtime.TarlRuntime``.  Passing it here
        (rather than importing at module load) keeps thirsty_lang decoupled
        from tarl unless governance is actually used.  Returns self.
        """
        self.tarl_runtime = runtime
        return self

    def set_authority(self, authority) -> "Interpreter":
        """Set a *self-asserted* authority (a bare string subject).

        This carries no authenticity: ``authority_authenticated`` stays False and
        no grants are bound. In hardened mode such an authority cannot pass a
        gated capability. Use :meth:`set_verified_authority` for a signed
        credential. Passing a ``VerifiedAuthority`` here is also accepted.
        """
        from utf.tarl.authority import VerifiedAuthority

        if isinstance(authority, VerifiedAuthority):
            return self.set_verified_authority(authority)
        with self._restrictions.lock:
            self.authority = authority
            self.authority_authenticated = False
            self.authority_grants = ()
            self._verified_authority = None
        return self

    def set_verified_authority(self, verified) -> "Interpreter":
        """Bind an authenticated authority resolved from a signed claim.

        ``verified`` is a ``utf.tarl.authority.VerifiedAuthority``. Its subject,
        grants, and authenticity flag are injected into every governance context.
        """
        with self._restrictions.lock:
            self.authority = verified.subject
            self.authority_authenticated = bool(verified.authenticated)
            self.authority_grants = tuple(verified.grants)
            self._verified_authority = verified
        return self

    def set_hardened(self, hardened: bool = True) -> "Interpreter":
        """Enable the hardened posture (authenticated authority + Ed25519 proofs
        required at every governed gate, else fail closed)."""
        self.hardened = hardened
        return self

    def set_path_guard(self, roots) -> "Interpreter":
        """Confine governed ``thirst::fs`` targets to ``roots`` (C042).

        ``roots`` is an iterable of allowed directory roots, or a ready
        ``utf.tarl.pathguard.PathGuard``. Once set, file capabilities are
        brokered on the canonical path. Guarded reads, existence checks,
        directory listings, file writes, creation, removal and local source
        imports use held handles. With no guard, file operation
        targets keep their operation-prefixed form."""
        from utf.tarl.pathguard import PathGuard

        if roots is None or isinstance(roots, PathGuard):
            self.path_guard = roots
        else:
            self.path_guard = PathGuard(list(roots))
        return self

    def make_broker(self, *, source_integrity: str | None = None) -> CapabilityBroker:
        """Build a :class:`~utf.tarl.broker.CapabilityBroker` bound to this
        interpreter's runtime, authority, hardened posture, and path guard.

        This is the *single* mediation point: the in-language capability gate
        (:meth:`_gate_capability`) and any out-of-language adapters (FFI, MCP/
        agent tools, subprocess wrappers) all broker through an identically
        configured broker, so there is one enforcement path, not two."""
        authority = (
            self._verified_authority
            if self._verified_authority is not None
            else (self.authority or "")
        )
        return CapabilityBroker(
            self.tarl_runtime,
            authority=authority,
            require_authenticated=self.hardened,
            path_guard=self.path_guard,
            source_integrity=source_integrity,
        )

    def _authority_context(self) -> dict:
        """Authority fields merged into every governance evaluation context."""
        return {
            "authority": self.authority or "",
            "authority_subject": self.authority or "",
            "authority_authenticated": self.authority_authenticated,
            "authority_grants": list(self.authority_grants),
        }

    def _hardened_precheck(self, action: str, target: str):
        """Hardened-mode gate prerequisites, evaluated before policy routing.

        Returns a fail-closed ``GovernanceViolation`` to raise, or None when the
        prerequisites hold. Enforces: an authenticated authority, and a runtime
        configured to emit Ed25519-signed proofs (non-repudiable audit).
        """
        from utf.tarl.spec import TarlVerdict

        reason = None
        if self.authority_authenticated and self._verified_authority is not None:
            try:
                now = (
                    self.tarl_runtime._now() if self.tarl_runtime is not None else None
                )
                reason = self._verified_authority.authorization_error(now)
            except Exception as exc:
                reason = f"authority validity check failed: {exc}"
        if reason is None and self.hardened and not self.authority_authenticated:
            reason = (
                "hardened mode requires an authenticated (signed) "
                "authority; a self-asserted authority is not sufficient"
            )
        elif (
            reason is None
            and self.hardened
            and getattr(self.tarl_runtime, "_signing_alg", "") != "ed25519"
        ):
            reason = (
                "hardened mode requires Ed25519-signed proofs; configure "
                "an Ed25519 signing key on the runtime"
            )
        if reason is None:
            return None
        proof = self._make_decision_proof(
            source="<fail-closed: hardened-mode prerequisite>",
            context={
                **self._authority_context(),
                "action": action,
                "target": str(target),
            },
            verdict=TarlVerdict.DENY,
            matched_condition="",
            trace=[
                {
                    "kind": "fail-closed",
                    "action": action,
                    "target": str(target),
                    "reason": reason,
                }
            ],
        )
        self._last_proof = proof
        return GovernanceViolation(f"{action} {target}", reason, proof)

    def _execute_governed_function_decl(self, stmt: GovernedFunctionDecl):
        """Define a top-level governed function with full contract enforcement."""
        declaration_env = self.env

        def fn(*args):
            self._require_parameter_bindings(stmt.name, stmt.params)
            args = self._complete_arguments(
                stmt.name, stmt.params, stmt.defaults, args, declaration_env
            )
            self._accept_arguments(
                stmt.params, args, declaration_env, check_scalars=True
            )
            old_env = self.env
            self.env = declaration_env.enter_scope()
            context = {}
            for (pname, _), val in zip(stmt.params, args, strict=True):
                self.env.define(pname, val, is_mut=False)
                context[pname] = val
            try:
                return self._run_governed(stmt, context, top_level=True)
            finally:
                self.env = old_env

        bound = self._bind_callable(
            fn,
            effects=checked_effects(stmt.effects),
            parameters=tuple(name for name, _ in stmt.params),
            required=len(stmt.params) - len(stmt.defaults),
            signature=partial(
                self._callable_signature,
                stmt.params,
                stmt.return_type,
                declaration_env,
                len(stmt.params) - len(stmt.defaults),
            ),
        )
        self.env.define(stmt.name, bound, is_mut=False)
        return bound

    def _run_governed(self, decl: GovernedFunctionDecl, context: dict, top_level: bool):
        """Enforce entry contracts, run the body, then enforce exit contracts.

        Params are assumed already bound in the current scope. ``top_level``
        gates the cross-mode guard (E053): it applies to module-level governed
        functions, not to method contracts (which are design-by-contract
        assertions valid in any mode).
        """
        allowed, reason, proof = self._enforce_governance(
            context, decl, phase="entry", enforce_mode_guard=top_level
        )
        if proof is not None:
            self._last_proof = proof
        if not allowed:
            raise GovernanceViolation(decl.name, reason, proof)
        self._execution_domain.checkpoint()

        result = None
        try:
            result = self._execute(decl.body)
        except ReturnException as e:
            result = e.value

        # Validate the return before exit predicates can observe and mutate it.
        self._accept_container(
            result, decl.return_type, self.env.parent or self.env, check_scalars=True
        )
        # Exit contracts: bind `result` so ensures/invariant can reference it.
        self.env.define("result", result, is_mut=False)
        exit_ctx = dict(context)
        exit_ctx["result"] = result
        allowed, reason, proof = self._enforce_governance(
            exit_ctx, decl, phase="exit", enforce_mode_guard=top_level
        )
        if proof is not None:
            self._last_proof = proof
        if not allowed:
            raise GovernanceViolation(decl.name, reason, proof)
        self._execution_domain.checkpoint()
        return result

    def _eval_predicate(self, expr, annotation, label):
        """Evaluate a governance predicate; return (ok, reason)."""
        try:
            if self._evaluate(expr):
                return (True, "")
            return (False, f"{label} failed: {annotation or '<expr>'}")
        except ExecutionError:
            raise
        except Exception as exc:
            return (False, f"{label} error: {exc}")

    def _contract_predicates(self, decl, phase):
        """Yield (expr, annotation, label) for the contract predicates that
        apply at this boundary: requires + invariant on entry, ensures +
        invariant on exit. Empty when ``decl`` carries no contract.
        """
        if decl is None:
            return
        if phase == "entry":
            if getattr(decl, "requires_expr", None) is not None:
                yield (decl.requires_expr, decl.requires_annotation, "precondition")
            if getattr(decl, "invariant_expr", None) is not None:
                yield (
                    decl.invariant_expr,
                    decl.invariant_annotation,
                    "invariant (entry)",
                )
        else:
            if getattr(decl, "ensures_expr", None) is not None:
                yield (decl.ensures_expr, decl.ensures_annotation, "postcondition")
            if getattr(decl, "invariant_expr", None) is not None:
                yield (
                    decl.invariant_expr,
                    decl.invariant_annotation,
                    "invariant (exit)",
                )

    def _make_contract_proof(
        self, decl, phase, context, verdict, matched_condition, trace
    ):
        """Proof certificate for a design-by-contract verdict (Fix: every
        governed boundary decision carries a proof, not just policy ones)."""
        from utf.tarl.spec import TarlVerdict
        from utf.thirsty_lang.governed_values import (
            GovernedValueError,
            project_governed_context,
        )

        name = getattr(decl, "name", "<anon>") if decl is not None else "<anon>"
        source = f"contract:{name}:{phase}"
        try:
            proof_context = project_governed_context(context)
        except GovernedValueError as exc:
            # This certificate binds a bounded rejection diagnostic, not a
            # representation of an unsupported host object or its repr hooks.
            verdict = TarlVerdict.DENY
            proof_context = {
                "action": name,
                "phase": phase,
                "context_projection_error": str(exc),
            }
            trace = [*trace, {"kind": "projection-rejected", "reason": str(exc)}]
        return self._make_decision_proof(
            source=source,
            context=proof_context,
            verdict=verdict,
            matched_condition=matched_condition,
            trace=trace,
        )

    def _governed_context_denial(
        self,
        context,
        decl,
        phase,
        reason,
        *,
        expected_hash=None,
        observed_hash=None,
        prior_proof=None,
    ):
        """Bind a failed value snapshot check to a separate DENY certificate."""
        from utf.tarl.spec import TarlVerdict

        trace = {
            "kind": "governed-context-integrity",
            "phase": phase,
            "matched": False,
            "reason": reason,
            "expected_context_hash": expected_hash,
            "observed_context_hash": observed_hash,
        }
        if prior_proof is not None:
            trace["prior_policy_hash"] = prior_proof.policy_hash
            trace["prior_context_hash"] = prior_proof.context_hash
        proof = self._make_contract_proof(
            decl, phase, context, TarlVerdict.DENY, reason, [trace]
        )
        self._last_proof = proof
        return False, reason, proof

    def _check_governed_context(
        self, context, decl, phase, expected: "GovernedCheckpoint", prior_proof=None
    ):
        """Check the admitted values, dictionary order and container sharing."""
        from utf.tarl.context import ContextResolutionError
        from utf.thirsty_lang.governed_values import (
            GovernedValueError,
            governed_checkpoint,
        )

        try:
            observed = governed_checkpoint(context)
        except (ContextResolutionError, GovernedValueError) as exc:
            return self._governed_context_denial(
                context,
                decl,
                phase,
                str(exc),
                expected_hash=expected.context_hash,
                prior_proof=prior_proof,
            )
        if observed != expected:
            reason = f"governed {phase} context changed during authorization"
            if observed.context_hash == expected.context_hash:
                reason += " (dictionary order or container sharing changed)"
            return self._governed_context_denial(
                context,
                decl,
                phase,
                reason,
                expected_hash=expected.context_hash,
                observed_hash=observed.context_hash,
                prior_proof=prior_proof,
            )
        return None

    def _enforce_governance(
        self, context: dict, decl=None, phase="entry", enforce_mode_guard=True
    ):
        """Check local contracts and every active caller's function policy."""
        frames = _merge_execution_frames(
            (self._execution_frame(), *_EXECUTION_FRAMES.get())
        )
        _check_imported_sources(frames)
        owners = [self]
        seen_bindings = {self._policy_binding_key()}
        for frame in frames:
            owner = frame.owner
            if not (frame.governed or owner._governance_is_required()):
                continue
            key = owner._policy_binding_key()
            if key not in seen_bindings:
                seen_bindings.add(key)
                owners.append(owner)
        snapshots = [
            (frame.owner, frame.owner._authorization_snapshot()) for frame in frames
        ]
        name = decl.name if decl is not None else "<call>"
        try:
            from utf.tarl.context import ContextResolutionError
            from utf.thirsty_lang.governed_values import (
                GovernedValueError,
                governed_checkpoint,
            )

            if phase == "entry" and decl is not None and "result" in context:
                return self._governed_context_denial(
                    context,
                    decl,
                    phase,
                    "reserved governed parameter name 'result' conflicts with the exit result binding",
                )
            try:
                checkpoint = governed_checkpoint(context)
            except (ContextResolutionError, GovernedValueError) as exc:
                return self._governed_context_denial(context, decl, phase, str(exc))
            allowed, reason, proof = self._enforce_governance_local(
                context,
                decl,
                phase,
                enforce_mode_guard,
                expected_checkpoint=checkpoint,
            )
            if not allowed:
                return allowed, reason, proof
            context_denial = self._check_governed_context(
                context, decl, phase, checkpoint, proof
            )
            if context_denial is not None:
                return context_denial
            if phase != "entry":
                return allowed, reason, proof
            for owner in owners[1:]:
                allowed, reason, caller_proof = owner._enforce_governance_local(
                    context,
                    decl,
                    "entry",
                    False,
                    check_contracts=False,
                    expected_checkpoint=checkpoint,
                )
                owner._last_proof = caller_proof
                if caller_proof is not None:
                    proof = caller_proof
                if not allowed:
                    return False, reason, proof
                context_denial = self._check_governed_context(
                    context, decl, phase, checkpoint, proof
                )
                if context_denial is not None:
                    return context_denial
            for owner, snapshot in snapshots:
                violation = owner._changed_authorization(snapshot, name, name)
                violation = violation or owner._hardened_precheck(name, name)
                if violation is not None:
                    return False, violation.reason, violation.proof
            for owner, snapshot in snapshots:
                violation = owner._changed_authorization(snapshot, name, name)
                if violation is not None:
                    return False, violation.reason, violation.proof
            context_denial = self._check_governed_context(
                context, decl, phase, checkpoint, proof
            )
            if context_denial is not None:
                return context_denial
            return True, reason, proof
        except GovernanceViolation as denied:
            return False, denied.reason, denied.proof
        except ExecutionError:
            raise
        except Exception as error:
            from utf.tarl.spec import TarlVerdict

            reason = f"governance evaluation failed: {error}"
            proof = self._make_decision_proof(
                source="<fail-closed: governed call evaluation error>",
                context={"action": name},
                verdict=TarlVerdict.DENY,
                matched_condition="",
                trace=[{"kind": "fail-closed", "reason": reason}],
            )
            return False, reason, proof

    def _enforce_governance_local(
        self,
        context: dict,
        decl=None,
        phase="entry",
        enforce_mode_guard=True,
        *,
        check_contracts=True,
        expected_checkpoint: "GovernedCheckpoint",
    ):
        """Decide whether a governed call boundary is allowed.

        Returns ``(allowed, reason, proof)``. Design-by-contract predicates
        (requires/invariant at entry; ensures/invariant at exit) hold unless a
        declared predicate fails. The TARL layer adds deny-by-default access
        control when a policy engine + authority are configured. Every decision
        on a contract-bearing boundary carries a proof — ALLOW and DENY alike.
        """
        from utf.tarl.spec import TarlVerdict

        authorization_snapshot = self._authorization_snapshot()
        authorization_runtime = self.tarl_runtime
        proof = None
        if phase == "entry":
            # Cross-mode guard (E053): top-level governed fn from core is denied.
            if (
                decl is not None
                and enforce_mode_guard
                and not self._governance_is_required()
            ):
                return (False, "governed function invoked outside governed mode", None)

        # Design-by-contract predicates for this phase.
        trace = []
        predicates = self._contract_predicates(decl, phase) if check_contracts else ()
        for expr, ann, label in predicates:
            ok, reason = self._eval_predicate(expr, ann, label)
            trace.append(
                {
                    "predicate": label,
                    "annotation": ann or "<expr>",
                    "phase": phase,
                    "result": "pass" if ok else "fail",
                }
            )
            if not ok:
                deny = self._make_contract_proof(
                    decl, phase, context, TarlVerdict.DENY, ann or "", trace
                )
                self._last_proof = deny
                return (False, reason, deny)
            context_denial = self._check_governed_context(
                context, decl, phase, expected_checkpoint, proof
            )
            if context_denial is not None:
                return context_denial
        if trace:  # contract was checked and held → certify it
            proof = self._make_contract_proof(
                decl, phase, context, TarlVerdict.ALLOW, "", trace
            )

        if phase == "entry":
            # TARL policy routing (deny-by-default access control). A policy
            # proof supersedes the contract proof as the boundary certificate.
            if (
                self._governance_is_required()
                and decl is not None
                and (self.tarl_runtime is None or self.authority is None)
            ):
                reason = "governed function requires a policy engine and authority"
                deny = self._make_contract_proof(
                    decl,
                    phase,
                    context,
                    TarlVerdict.DENY,
                    reason,
                    trace + [{"kind": "fail-closed", "phase": phase, "reason": reason}],
                )
                self._last_proof = deny
                return (False, reason, deny)
            if self.tarl_runtime is not None and self.authority is not None:
                from utf.tarl.context import (
                    ContextResolutionError,
                    prepare_context,
                )
                from utf.thirsty_lang.governed_values import (
                    GovernedValueError,
                    governed_call_context,
                    project_governed_context,
                )

                # Hardened-mode prerequisites fail closed before policy routing.
                action_name = decl.name if decl is not None else "<call>"
                hardened_violation = self._hardened_precheck(action_name, action_name)
                if hardened_violation is not None:
                    return (False, hardened_violation.reason, hardened_violation.proof)
                context_denial = self._check_governed_context(
                    context, decl, phase, expected_checkpoint, proof
                )
                if context_denial is not None:
                    return context_denial
                try:
                    policy_ctx = governed_call_context(
                        action_name,
                        project_governed_context(context),
                        self._authority_context(),
                    )
                except (ContextResolutionError, GovernedValueError) as exc:
                    deny_trace = trace + [
                        {
                            "kind": "context-layer-conflict",
                            "phase": phase,
                            "matched": False,
                            "reason": str(exc),
                        }
                    ]
                    deny = self._make_contract_proof(
                        decl,
                        phase,
                        context,
                        TarlVerdict.DENY,
                        str(exc),
                        deny_trace,
                    )
                    self._last_proof = deny
                    return (False, str(exc), deny)
                ensure_schema = getattr(
                    self.tarl_runtime, "ensure_context_schema", None
                )
                if callable(ensure_schema):
                    ensure_schema()
                context_denial = self._check_governed_context(
                    context, decl, phase, expected_checkpoint, proof
                )
                if context_denial is not None:
                    return context_denial
                policy_context_hash = prepare_context(policy_ctx).original_context_hash
                decision, proof = self.tarl_runtime.evaluate_with_proof(policy_ctx)
                context_denial = self._check_governed_context(
                    context, decl, phase, expected_checkpoint, proof
                )
                if context_denial is not None:
                    return context_denial
                if decision.verdict == TarlVerdict.ALLOW:
                    from utf.tarl.verifier import (
                        positive_context_authority_admissible,
                    )

                    if not positive_context_authority_admissible(proof):
                        reason = (
                            "positive verdict inadmissible: exact context "
                            "schema validation was not proof-bound"
                        )
                        deny_trace = trace + [
                            {
                                "kind": "inadmissible-positive-verdict",
                                "phase": phase,
                                "matched": False,
                                "reason": reason,
                            }
                        ]
                        deny = self._make_contract_proof(
                            decl,
                            phase,
                            context,
                            TarlVerdict.DENY,
                            reason,
                            deny_trace,
                        )
                        self._last_proof = deny
                        return (False, reason, deny)
                    if proof.original_context_hash != policy_context_hash:
                        return self._governed_context_denial(
                            context,
                            decl,
                            phase,
                            "policy proof context does not bind submitted function arguments",
                            expected_hash=policy_context_hash,
                            observed_hash=proof.original_context_hash,
                            prior_proof=proof,
                        )
                if decision.verdict != TarlVerdict.ALLOW:
                    return (
                        False,
                        decision.reason or f"policy verdict: {decision.verdict}",
                        proof,
                    )
                # Providers and durable audit writes can take time or revoke a
                # credential. Revalidate once more at the handoff to execution.
                final_violation = self._changed_authorization(
                    authorization_snapshot, action_name, action_name
                )
                if final_violation is None:
                    final_violation = self._hardened_precheck(action_name, action_name)
                if final_violation is None:
                    final_violation = self._changed_authorization(
                        authorization_snapshot, action_name, action_name
                    )
                if final_violation is not None:
                    archive = getattr(authorization_runtime, "_archive", None)
                    if archive is not None and final_violation.proof is not None:
                        try:
                            archive.store(final_violation.proof)
                        except Exception:
                            # A failed denial record never turns into permission.
                            pass
                    return (False, final_violation.reason, final_violation.proof)
        changed = self._changed_authorization(
            authorization_snapshot, getattr(decl, "name", "<call>"), "<function>"
        )
        if changed is not None:
            return (False, changed.reason, changed.proof)
        return (True, "allowed", proof)

    def _call_user_fn(
        self,
        func_decl: FunctionDecl | GovernedFunctionDecl,
        args: list,
        this_obj: object = None,
    ) -> object:
        params = list(func_decl.params)
        self._require_parameter_bindings(
            func_decl.name, params, bound_receiver=this_obj is not None
        )
        receiver_name = None
        if this_obj is not None and params and params[0][0] in ("self", "this"):
            receiver_name = params.pop(0)[0]
        old_env = self.env
        declaration_env = (
            this_obj.declaration_env
            if isinstance(this_obj, FountainInstance)
            else self.env
        )
        args = self._complete_arguments(
            func_decl.name,
            params,
            func_decl.defaults,
            args,
            declaration_env,
            (receiver_name, this_obj) if this_obj is not None else None,
        )
        self._accept_arguments(params, args, declaration_env, check_scalars=True)
        if isinstance(func_decl, GeneratorDecl):
            from utf.thirsty_lang.generator_support import generator_paths

            bindings = {
                pname: value for (pname, _), value in zip(params, args, strict=True)
            }
            bindings["this"] = this_obj
            if receiver_name is not None:
                bindings[receiver_name] = this_obj
            suspensions = generator_paths(func_decl.body)
            with _execution_scope(
                (self._execution_frame(checked_effects(func_decl.effects)),)
            ):
                return self._make_generator_value(
                    func_decl.body,
                    declaration_env,
                    bindings,
                    suspensions,
                    func_decl.return_type,
                )
        self.env = declaration_env.enter_scope()
        # Bind the receiver for fountain methods. Two conventions are supported:
        #   * the `this` keyword (no receiver parameter declared), and
        #   * an explicit leading `self`/`this` parameter.
        # `this` is always bound so `this.field` resolves; if the method also
        # declares a leading self parameter, it receives the instance and is
        # not consumed from the caller's positional arguments.
        context = {}
        if this_obj is not None:
            self.env.define("this", this_obj, is_mut=False)
            context[receiver_name or "this"] = this_obj
            if receiver_name is not None:
                self.env.define(receiver_name, this_obj, is_mut=False)
        for (pname, _), val in zip(params, args, strict=True):
            self.env.define(pname, val, is_mut=False)
            context[pname] = val
        try:
            with _execution_scope(
                (self._execution_frame(checked_effects(func_decl.effects)),)
            ):
                if isinstance(func_decl, GovernedFunctionDecl):
                    # Method contracts: DBC enforcement, no cross-mode guard.
                    return self._run_governed(func_decl, context, top_level=False)
                result = None
                try:
                    result = self._execute(func_decl.body)
                except ReturnException as e:
                    result = e.value
                return self._accept_container(
                    result, func_decl.return_type, declaration_env, check_scalars=True
                )
        finally:
            self.env = old_env

    def _evaluate_impl(self, expr: Expr) -> Any:
        """Evaluate an expression and return its value."""
        self._execution_domain.checkpoint(step=True)
        try:
            return self._evaluate_node(expr)
        finally:
            self._execution_domain.checkpoint()

    def _evaluate_node(self, expr: Expr) -> Any:
        if isinstance(expr, IntLiteral):
            return expr.value
        elif isinstance(expr, FloatLiteral):
            return expr.value
        elif isinstance(expr, StringLiteral):
            return expr.value
        elif isinstance(expr, BoolLiteral):
            return expr.value
        elif isinstance(expr, NoneLiteral):
            return None
        elif isinstance(expr, ErrorLiteral):
            return Exception(expr.value)
        elif isinstance(expr, QuenchedLiteral):
            return {
                "type": expr.type_param,
                "value": self._evaluate(expr.value) if expr.value else None,
            }
        elif isinstance(expr, ResultLiteral):
            return ResultValue(expr.is_ok, self._evaluate(expr.value))
        elif isinstance(expr, AssignStmt):
            raise RuntimeError("assignment cannot be used as an expression")
        elif isinstance(expr, Identifier):
            if expr.name == "__error__":
                raise RuntimeError("cannot execute a parser recovery placeholder")
            value = self.env.get(expr.name)
            if (
                id(value) in self._builtin_callables
                and self._builtin_callables[id(value)] is value
            ):
                return self._bind_callable(value)
            if getattr(value, "__self__", None) is self and getattr(
                value, "__func__", None
            ) in (Interpreter._builtin_print, Interpreter._builtin_pour):
                return self._bind_callable(value)
            return value
        elif isinstance(expr, TypeTest):
            value = self._evaluate(expr.value)
            target = self._container_type(
                expr.annotation, self.env, check_scalars=True, require_initialized=True
            )
            if not isinstance(target, TYPE_TEST_TARGETS):
                raise TypeError(f"Unsupported runtime type test: {expr.annotation}")
            return matches_runtime_type(value, target)
        elif isinstance(expr, BinaryOp):
            return self._evaluate_binary(expr)
        elif isinstance(expr, UnaryOp):
            return self._evaluate_unary(expr)
        elif isinstance(expr, GeneratorExpr):
            from utf.thirsty_lang.generator_support import generator_paths

            return self._make_closure(
                expr.params,
                expr.body,
                return_type=expr.return_type,
                effects=expr.effects,
                defaults=expr.defaults,
                suspensions=generator_paths(expr.body),
            )
        elif isinstance(expr, LambdaExpr):
            return self._make_closure(
                expr.params,
                expr.body,
                return_type=expr.return_type,
                defaults=expr.defaults,
            )
        elif isinstance(expr, CallExpr):
            return self._evaluate_call(expr)
        elif isinstance(expr, PipeExpr):
            return self._evaluate_pipe(expr)
        elif isinstance(expr, GuardExpr):
            return self._evaluate_guard(expr)
        elif isinstance(expr, FloodExpr):
            return self._evaluate_flood(expr)
        elif isinstance(expr, DripExpr):
            return self._evaluate_drip(expr)
        elif isinstance(expr, EvaporateExpr):
            return self._evaluate_evaporate(expr)
        elif isinstance(expr, CondenseExpr):
            return self._evaluate_condense(expr)
        elif isinstance(expr, ReservoirComprehension):
            reservoir_result: list[Any] = []
            self._evaluate_comprehension(
                expr, lambda: reservoir_result.append(self._evaluate(expr.projection))
            )
            return reservoir_result
        elif isinstance(expr, SetComprehension):
            return _OrderedSet(
                populate=lambda add: self._evaluate_comprehension(
                    expr, lambda: add(self._evaluate(expr.projection))
                )
            )
        elif isinstance(expr, DictComprehension):
            dictionary_result: dict[Any, Any] = {}
            self._evaluate_comprehension(
                expr,
                lambda: self._add_dictionary_entry(
                    dictionary_result, expr.key, expr.value
                ),
            )
            return dictionary_result
        elif isinstance(expr, ArrayLiteral):
            return [self._evaluate_impl(e) for e in expr.elements]
        elif isinstance(expr, DictLiteral):
            result: dict[Any, Any] = {}
            for key_expr, value_expr in expr.items:
                self._add_dictionary_entry(result, key_expr, value_expr)
            return result
        elif isinstance(expr, MemberAccess):
            return self._evaluate_member(expr)
        elif isinstance(expr, SanitizeExpr):
            raise NotImplementedError(
                "sanitize requires an explicit validator or encoding"
            )
        elif isinstance(expr, ArmorExpr):
            raise NotImplementedError("armor has no protection implementation")
        elif isinstance(expr, NewExpr):
            return self._evaluate_new(expr)
        elif isinstance(expr, CascadeCall):
            return self._execute_cascade(expr)
        elif isinstance(expr, SymbolExpr):
            return expr.symbol_name
        elif isinstance(expr, PipelineExpr):
            return self._evaluate_pipeline(expr)
        elif isinstance(expr, CombineExpr):
            return self._evaluate_combine(expr)
        elif isinstance(expr, Subscript):
            return self._evaluate_subscript(expr)
        elif isinstance(expr, SliceExpr):
            return self._evaluate_slice(expr)
        raise NotImplementedError(f"unsupported expression: {type(expr).__name__}")

    def _evaluate_subscript(self, expr: Subscript) -> object:
        """obj[index] — index a reservoir (list), dict, or string."""
        obj = self._evaluate_impl(expr.obj)
        index = self._evaluate_impl(expr.index)
        return self._builtin_get(obj, index)

    def _evaluate_slice(self, expr: SliceExpr) -> object:
        """Evaluate receiver and provided bounds once, then validate and slice."""
        obj = self._evaluate_impl(expr.obj)
        start = self._evaluate_impl(expr.start) if expr.start is not None else None
        stop = self._evaluate_impl(expr.stop) if expr.stop is not None else None
        step = self._evaluate_impl(expr.step) if expr.step is not None else None
        return get_slice(obj, start, stop, step)

    def _evaluate_binary(self, expr: BinaryOp) -> object:
        left = self._evaluate_impl(expr.left)
        op = expr.op
        if op == TokenType.AND:
            return left and self._evaluate_impl(expr.right)
        if op == TokenType.OR:
            return left or self._evaluate_impl(expr.right)
        right = self._evaluate_impl(expr.right)
        if op in (TokenType.EQEQ, TokenType.NE) and (left is None or right is None):
            return left is right if op == TokenType.EQEQ else left is not right
        if type(left) is bool or type(right) is bool:
            if op not in (TokenType.EQEQ, TokenType.NE) or type(left) is not type(
                right
            ):
                raise TypeError(
                    "Bool operands support only Boolean equality and logical operators"
                )
        if (
            op in (TokenType.PLUS, TokenType.MINUS, TokenType.STAR, TokenType.SLASH, TokenType.PERCENT)
            and type(left) in (int, float)
            and type(right) in (int, float)
        ):
            check_integer_arithmetic(left, right, product=op == TokenType.STAR)
        if op in _COMPARISONS:
            return compare_values(left, right, _COMPARISONS[op])
        if op == TokenType.PLUS:
            kind = type(left)
            if kind is type(right) and (
                kind is str or kind is list or kind is tuple or kind is bytes
            ):
                check_sequence_concatenation(left, right)
            result = left + right
            check_integer_arithmetic(result)
            return result
        elif op == TokenType.MINUS:
            result = left - right
            check_integer_arithmetic(result)
            return result
        elif op == TokenType.STAR:
            if type(left) in (str, list, tuple, bytes):
                return repeat_sequence(left, right)
            if type(right) in (str, list, tuple, bytes):
                return repeat_sequence(right, left)
            result = left * right
            check_integer_arithmetic(result)
            return result
        elif op == TokenType.SLASH:
            return left / right
        elif op == TokenType.PERCENT:
            if type(left) is bytes or type(right) is bytes:
                raise TypeError("Bytes do not support the remainder operator")
            return left % right
        raise NotImplementedError(f"unsupported binary operator: {op}")

    def _evaluate_unary(self, expr: UnaryOp) -> object:
        operand = self._evaluate_impl(expr.operand)
        if expr.op == TokenType.MINUS:
            if type(operand) is bool:
                raise TypeError("Bool operands do not support arithmetic negation")
            check_integer_arithmetic(operand)
            return -operand
        elif expr.op == TokenType.NOT:
            return not operand
        raise NotImplementedError(f"unsupported unary operator: {expr.op}")

    @staticmethod
    def _order_call(callee, args, names):
        if not names:
            return args
        signature = (
            callee.__dict__.get("_thirsty_parameters")
            if type(callee) is PythonFunction
            else None
        )
        parameters, required = signature if signature is not None else (None, 0)
        return [
            _OMITTED_ARGUMENT if index is None else args[index]
            for index in argument_order(parameters, len(args), names, required)
        ]

    @staticmethod
    def _receiver_parameters(params) -> tuple[str, ...]:
        if params and params[0][0] in ("self", "this"):
            params = params[1:]
        return tuple(name for name, _ in params)

    def _evaluate_call(self, expr: CallExpr) -> object:
        callee = self._evaluate_impl(expr.callee)
        args = [self._evaluate_impl(a) for a in expr.args]
        if callable(callee):
            return self._invoke(callee, *self._order_call(callee, args, expr.arg_names))
        raise TypeError(f"Cannot call non-callable: {callee}")

    def _evaluate_pipe(self, expr: PipeExpr) -> object:
        left = self._evaluate_impl(expr.left)
        right = self._evaluate_impl(expr.right)
        if callable(right):
            return self._invoke(right, left)
        return left

    def _evaluate_guard(self, expr: GuardExpr) -> object:
        condition = self._evaluate_impl(expr.condition)
        if condition:
            return self._evaluate_impl(expr.expr)
        return None

    def _evaluate_flood(self, expr: FloodExpr) -> object:
        """flood <target> — fill a reservoir from a value.

        If the target is already a reservoir (list) it is returned as-is;
        otherwise the value is wrapped into a fresh single-element reservoir.
        """
        target = self._evaluate_impl(expr.target)
        if isinstance(target, list):
            return target
        return [target]

    def _evaluate_drip(self, expr: DripExpr) -> object:
        target = self._evaluate_impl(expr.target)
        if isinstance(target, list) and target:
            return target.pop()
        return None

    def _evaluate_evaporate(self, expr: EvaporateExpr) -> object:
        """evaporate <target> — release a resource; empties a reservoir/map."""
        target = self._evaluate_impl(expr.target)
        if isinstance(target, (list, dict)):
            checked_removal(target, target.clear)
        return None

    def _evaluate_condense(self, expr: CondenseExpr) -> object:
        target = self._evaluate_impl(expr.target)
        if isinstance(target, dict):
            return target.get("value")
        return None

    def _bind_fountain_method(
        self, obj: FountainInstance, method: FunctionDecl | GovernedFunctionDecl
    ):
        owner = obj.interpreter or self
        parameters = owner._receiver_parameters(method.params)
        params = method.params[len(method.params) - len(parameters) :]
        required = len(parameters) - len(method.defaults)
        return owner._bind_callable(
            lambda *a: owner._call_user_fn(method, list(a), this_obj=obj),
            frames=obj.execution_frames or (owner._execution_frame(),),
            parameters=parameters,
            required=required,
            signature=partial(
                owner._callable_signature,
                params,
                method.return_type,
                obj.declaration_env,
                required,
            ),
        )

    def _evaluate_member(self, expr: MemberAccess) -> object:
        """obj.member — read a fountain field, bind a method, or index a map."""
        obj = self._evaluate_impl(expr.obj)
        name = expr.member
        if type(obj) is RangeValue:
            if name in ("start", "stop", "step", "length"):
                return getattr(obj, name)
            raise NameError(f"Range has no field '{name}'")
        if type(obj) is ResultValue:
            if name == "is_ok":
                return obj.is_ok
            if name == "is_err":
                return not obj.is_ok
            if name == "value":
                return obj.payload if obj.is_ok else None
            if name == "error":
                return None if obj.is_ok else obj.payload
            if name in ("unwrap", "unwrap_error"):
                return self._bind_callable(getattr(obj, name))
            raise NameError(f"Result has no field '{name}'")
        if isinstance(obj, type) and issubclass(obj, Enum):
            if name not in obj.__members__:
                raise NameError(f"'{obj.__name__}' has no variant '{name}'")
            return obj[name]
        layout = self._enum_layout(obj)
        if layout is not None:
            members = vars(obj)["_thirsty_enum_members"]
            if name not in members:
                raise NameError(f"'{layout.name}' has no variant '{name}'")
            return members[name]
        if isinstance(obj, StructInstance):
            if name not in obj.fields:
                raise NameError(f"'{obj.declaration.name}' has no field '{name}'")
            return obj.fields[name]
        if isinstance(obj, InterfaceInstance):
            if name not in obj.methods:
                raise NameError(f"'{obj.descriptor.name}' has no method '{name}'")
            return obj.methods[name]
        if isinstance(obj, FountainInstance):
            if name in obj.fields:
                return obj.fields[name]
            method = obj.methods.get(name)
            if method is not None:
                return self._bind_fountain_method(obj, method)
            raise NameError(f"'{obj.cls_decl.name}' has no member '{name}'")
        if isinstance(obj, _SourceNamespace):
            return obj.exports.get(name)
        if isinstance(obj, dict):
            return obj.get(name)
        raise TypeError(f"Cannot access member '{name}' on {type(obj).__name__}")

    def _evaluate_new(self, expr: NewExpr) -> object:
        constructor = self.env.get(expr.class_name)
        args = [self._evaluate_impl(a) for a in expr.args]
        if callable(constructor):
            return self._invoke(
                constructor, *self._order_call(constructor, args, expr.arg_names)
            )
        raise TypeError(f"Cannot instantiate non-callable: {expr.class_name}")

    def _evaluate_pipeline(self, expr: PipelineExpr) -> object:
        """TSCG pipeline ``left -> right``: feed the left value into the right
        operand when it is callable (same shape as the ``|`` pipe operator).

        ``PipelineExpr`` is a binary node (``left``/``right``); an earlier
        version walked a non-existent ``.steps`` list and raised AttributeError
        on any ``->`` expression.
        """
        left = self._evaluate_impl(expr.left)
        right = self._evaluate_impl(expr.right)
        if callable(right):
            return self._invoke(right, left)
        return right

    def _invoke(self, function, *args, **kwargs):
        self._execution_domain.checkpoint()
        try:
            return function(*args, **kwargs)
        finally:
            self._execution_domain.checkpoint()

    def _evaluate_combine(self, expr: CombineExpr) -> object:
        left = self._evaluate_impl(expr.left)
        right = self._evaluate_impl(expr.right)
        # Logical combine requires BOTH operands to be bool. A mixed
        # bool/non-bool must NOT coerce — silently doing so let a malformed
        # governance predicate authorize execution (fail-open). (review F3)
        if isinstance(left, bool) and isinstance(right, bool):
            if expr.op == "^":
                return left and right
            if expr.op == "||":
                return left or right
        # Charge each visited element before copying it into a fresh container.
        if isinstance(left, dict) and isinstance(right, dict):
            merged: dict[Any, Any] = {}
            for operand in (left, right):
                for key, value in operand.items():
                    self._execution_domain.checkpoint(step=True)
                    check_native_dictionary_key(key)
                    check_dictionary_entry(merged, key)
                    merged[key] = value
            return merged
        if isinstance(left, list) and isinstance(right, list):
            if type(left) is list and type(right) is list:
                check_sequence_concatenation(left, right)
            concatenated = []
            for reservoir in (left, right):
                for value in reservoir:
                    self._execution_domain.checkpoint(step=True)
                    concatenated.append(value)
            return concatenated
        # No silent drop of the left operand: an unsupported combination is a
        # hard error (governed evaluation treats it as fail-closed). (review F3)
        raise TypeError(
            f"operator '{expr.op}' cannot combine "
            f"{type(left).__name__} and {type(right).__name__}"
        )

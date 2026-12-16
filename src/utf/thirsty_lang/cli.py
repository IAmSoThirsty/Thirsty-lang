"""
Thirsty-Lang CLI — Command-line interface with all subcommands.
"""

import argparse
import json
import os
import re
import sys
import traceback
from collections.abc import Iterable
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, get_args

from utf.tarl.schema import ContextSchema
from utf.thirsty_lang import (
    __version__,
    async_dns,
    async_https,
    dns_tools,
    https_stream,
    https_tools,
    task_operations,
)
from utf.thirsty_lang.ast import (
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
    MorphDef,
    NewExpr,
    NoneLiteral,
    PipeExpr,
    PipelineExpr,
    PourStmt,
    QuenchedLiteral,
    ReservoirComprehension,
    ResultLiteral,
    ReturnStmt,
    SetComprehension,
    SipStmt,
    SliceExpr,
    SpillageStmt,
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
from utf.thirsty_lang.control_flow_instructions import (
    BranchInstruction,
    CleanupInstruction,
    ControlFlowInstruction,
    CStyleForInstruction,
    ForEachInstruction,
    LoopTransferInstruction,
    MatchInstruction,
    ReturnInstruction,
    SpillageInstruction,
    ThrowInstruction,
    TimesInstruction,
    WhileInstruction,
    YieldInstruction,
)
from utf.thirsty_lang.enum_values import EnumValue
from utf.thirsty_lang.execution import (
    DEFAULT_MAX_INTEGER_BITS,
    DEFAULT_MAX_TOTAL_SEQUENCE_UNITS,
    INTEGER_BIT_LIMIT_ERROR,
    INTEGER_BITS_ENV,
    MAX_INTEGER_BITS,
    TOTAL_COMPREHENSION_LIMIT_ERROR,
    ExecutionLimits,
    resolve_execution_mode,
)
from utf.thirsty_lang.expression_instructions import (
    BinaryInstruction,
    CombineInstruction,
    CondenseInstruction,
    DictComprehensionInstruction,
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
from utf.thirsty_lang.invocation_instructions import (
    CallInstruction,
    PipelineInstruction,
)
from utf.thirsty_lang.js_decimal import DECIMAL_RUNTIME, SHIELD_V1_DECIMAL_RUNTIME
from utf.thirsty_lang.sequence_comparison import MAX_COMPARISON_DEPTH
from utf.thirsty_lang.sequences import MAX_SEQUENCE_RESULT_UNITS, RESERVOIR_MODULE
from utf.thirsty_lang.shield_profile import (
    ShieldBody,
    checked_body,
    module_shield,
    public_record,
)
from utf.thirsty_lang.source_diagnostics import (
    JS_LOCATION_REPORT,
    DebugSite,
    emit_js_locations,
    mark_js_expression,
    mark_js_lines,
    runtime_location,
)
from utf.thirsty_lang.source_limits import SourceLimitError, read_source_text, walk_ast
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.write_instructions import (
    AssignValue,
    DeclareSymbol,
    DeclareVariable,
    IndexDestination,
    MemberDestination,
    WriteInstruction,
)

if TYPE_CHECKING:
    from utf.thirsty_lang.proof_obligations import DerivedContextSchema
    from utf.thirsty_lang.release_channel import ReleaseChannel


def _add_node_release_options(parser, *, required=False):
    trust = parser.add_mutually_exclusive_group(required=required)
    trust.add_argument(
        "--artifact-key-file",
        type=Path,
        metavar="FILE",
        help="Trusted artifact-signer public key",
    )
    trust.add_argument(
        "--release-store",
        type=Path,
        metavar="FILE",
        help="Operator-held store binding the active signed Node release",
    )
    parser.add_argument(
        "--release-channel", metavar="NAME", help="Expected channel name"
    )


def _add_execution_limit_options(parser, *, node=False):
    parser.add_argument("--max-steps", type=int, help="Maximum execution steps")
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        help=(
            "Wall-clock limit for the Node program and its policy subprocesses"
            if node
            else "Cooperative elapsed-time limit; cannot interrupt blocking host calls"
        ),
    )
    parser.add_argument("--max-call-depth", type=int, help="Maximum nested call depth")
    parser.add_argument(
        "--max-stdout-bytes",
        type=int,
        help="Maximum canonical UTF-8 bytes of guest stdout per run (default: 1048576)",
    )
    parser.add_argument(
        "--max-stdin-bytes",
        type=int,
        help="Maximum bytes of guest stdin per run (default: 1048576)",
    )
    parser.add_argument(
        "--max-file-input-bytes",
        type=int,
        help="Maximum guest file bytes read per run (default: 16777216)",
    )
    parser.add_argument(
        "--max-file-output-bytes",
        type=int,
        help="Maximum guest file payload bytes per run (default: 16777216)",
    )
    parser.add_argument(
        "--max-network-operations",
        type=int,
        help="Maximum network adapter operations per run (default: 256)",
    )
    parser.add_argument(
        "--max-network-input-bytes",
        type=int,
        help="Maximum bytes of network response payload delivered per run (default: 16777216)",
    )
    parser.add_argument(
        "--max-integer-bits",
        type=int,
        help=f"Maximum magnitude bits for Int arithmetic (default: {DEFAULT_MAX_INTEGER_BITS})",
    )
    parser.add_argument(
        "--max-comprehension-entries",
        type=int,
        help=f"Maximum entries per comprehension (default: {MAX_SEQUENCE_RESULT_UNITS})",
    )
    parser.add_argument(
        "--max-total-comprehension-entries",
        type=int,
        help=f"Maximum selected rows across a run (default: {MAX_SEQUENCE_RESULT_UNITS})",
    )
    parser.add_argument(
        "--max-total-sequence-units",
        type=int,
        help=f"Maximum native sequence result units per run (default: {DEFAULT_MAX_TOTAL_SEQUENCE_UNITS})",
    )


def _execution_limits(args):
    options = {
        name: value
        for name in (
            "max_steps",
            "timeout_seconds",
            "max_call_depth",
            "max_stdout_bytes",
            "max_stdin_bytes",
            "max_comprehension_entries",
            "max_total_comprehension_entries",
            "max_total_sequence_units",
            "max_file_input_bytes",
            "max_file_output_bytes",
            "max_network_operations",
            "max_network_input_bytes",
            "max_integer_bits",
        )
        if (value := getattr(args, name, None)) is not None
    }
    try:
        return ExecutionLimits(**options)
    except (TypeError, ValueError) as exc:
        print(f"Error: invalid execution limits: {exc}", file=sys.stderr)
        sys.exit(1)


def main():
    """Main entry point for the Thirsty-Lang CLI."""
    from utf.console import enable_utf8

    enable_utf8()
    parser = argparse.ArgumentParser(
        prog="thirsty",
        description="Thirsty-Lang: A governance-first programming language",
        epilog="For more information, see https://thirsty-lang.dev",
    )
    parser.add_argument(
        "--version", action="version", version=f"Thirsty-Lang {__version__}"
    )

    subparsers = parser.add_subparsers(dest="command", help="Subcommands")

    # run
    run_parser = subparsers.add_parser("run", help="Run a .thirsty file")
    _add_execution_limit_options(run_parser)
    run_parser.add_argument("file", nargs="?", help="Path to .thirsty file")
    run_parser.add_argument(
        "--trace", action="store_true", help="Enable execution tracing"
    )
    run_parser.add_argument(
        "--debug",
        action="store_true",
        help="Pause at guest statements in the operator console",
    )
    run_parser.add_argument(
        "--debug-commands",
        type=Path,
        metavar="FILE",
        help="Run the source debugger with commands from a UTF-8 file",
    )
    run_parser.add_argument(
        "--release",
        action="store_true",
        help="Suppress verbose error output, show user-friendly messages",
    )
    run_parser.add_argument(
        "--opt",
        type=int,
        choices=[0, 1, 2, 3],
        default=0,
        help="Optimization level (0-3)",
    )
    run_parser.add_argument(
        "--thirst-level",
        choices=["core", "governed"],
        default=None,
        help="Requested semantics; governance is required by default",
    )
    run_parser.add_argument(
        "--unsafe-core",
        action="store_true",
        help="Explicitly permit ungoverned compatibility execution; cannot be combined with security controls",
    )
    run_parser.add_argument(
        "--authority",
        type=str,
        help="Authority tag injected into the governance context for governed mode",
    )
    run_parser.add_argument(
        "--policy",
        type=str,
        help="Path to a .tarl policy file to route governed calls through",
    )
    run_parser.add_argument(
        "--path-guard-root",
        action="append",
        metavar="DIR",
        help="Select roots for canonical filesystem authorization (repeatable)",
    )
    run_parser.add_argument(
        "--context-schema",
        type=str,
        metavar="FILE",
        help=(
            "Explicit context schema JSON for governed policy authority; "
            "otherwise a complete schema is derived from the policy"
        ),
    )
    run_parser.add_argument(
        "--shield-run-id", metavar="ID", help="Enable independent stop for a shield run"
    )
    run_parser.add_argument(
        "--shield-generation",
        metavar="ID",
        help="Bind dispatch to the active shield generation",
    )
    run_parser.add_argument("--demo", action="store_true", help="Run demo program")
    run_parser.add_argument(
        "--locked",
        action="store_true",
        help="Require lockfile verification before executing",
    )
    run_parser.add_argument(
        "--hardened",
        action="store_true",
        help="Hardened posture: require an authenticated (signed) authority and Ed25519-signed proofs at every governed gate",
    )
    run_parser.add_argument(
        "--audit-db",
        metavar="FILE",
        help="Persist decision proofs in a local SQLite archive",
    )
    run_parser.add_argument(
        "--require-audit",
        action="store_true",
        help="Require --policy and --audit-db; deny effects when evidence cannot be persisted",
    )
    run_parser.add_argument(
        "--authority-token",
        type=str,
        metavar="FILE",
        help="Path to a signed authority claim (JSON) authenticating the authority",
    )
    run_parser.add_argument(
        "--authority-key",
        type=str,
        action="append",
        metavar="ID:HEX",
        help="Trusted issuer Ed25519 public key for verifying the authority token (deprecated: hex on argv is exposed; prefer --authority-key-file)",
    )
    run_parser.add_argument(
        "--authority-key-file",
        type=str,
        action="append",
        metavar="FILE",
        help="Trusted issuer Ed25519 public key file from 'tarl keygen' (repeatable)",
    )
    run_parser.add_argument(
        "--sign-proofs",
        type=str,
        metavar="ID:HEX",
        help="Ed25519 private seed (hex) the runtime uses to sign decision proofs (deprecated: hex on argv is exposed; prefer --sign-proofs-file)",
    )
    run_parser.add_argument(
        "--sign-proofs-file",
        type=str,
        metavar="FILE",
        help="Ed25519 proof-signer private key file from 'tarl keygen'",
    )

    contain_parser = subparsers.add_parser(
        "contain", help="Apply OS process limits to a run or run-js command",
        allow_abbrev=False,
    )
    contain_parser.add_argument(
        "--memory-bytes", type=int, metavar="BYTES",
        help="Maximum memory charged to the supervised process group",
    )
    contain_parser.add_argument(
        "--wall-seconds", type=float, metavar="SECONDS",
        help="Maximum elapsed time for the supervised command",
    )
    contain_parser.add_argument("run_arguments", nargs=argparse.REMAINDER, metavar="RUN ...")

    # repl
    repl_parser = subparsers.add_parser("repl", help="Start interactive REPL")
    _add_execution_limit_options(repl_parser)
    repl_parser.add_argument(
        "--trace", action="store_true", help="Show stack traces on errors"
    )
    repl_parser.add_argument(
        "--opt",
        type=int,
        choices=[0, 1, 2, 3],
        default=0,
        help="Optimization level (0-3)",
    )
    repl_parser.add_argument(
        "--thirst-level",
        choices=["core", "governed"],
        default=None,
        help="Requested semantics; governance is required by default",
    )
    repl_parser.add_argument(
        "--unsafe-core",
        action="store_true",
        help="Explicitly permit ungoverned compatibility execution",
    )

    # fmt
    fmt_parser = subparsers.add_parser("fmt", help="Format .thirsty files")
    fmt_parser.add_argument("files", nargs="+", help="Files to format")
    fmt_parser.add_argument(
        "--check", action="store_true", help="Check formatting without modifying"
    )

    # new
    new_parser = subparsers.add_parser(
        "new", help="Scaffold a new Thirsty-Lang project"
    )
    new_parser.add_argument("name", help="Project name")
    new_parser.add_argument(
        "--mode",
        choices=["core", "governed"],
        default="governed",
        help="Default governance mode",
    )

    check_parser = subparsers.add_parser(
        "check", help="Type-check a local source module and its dependencies"
    )
    check_parser.add_argument("file", type=Path, help="Entry .thirsty file")
    check_parser.add_argument(
        "--locked",
        action="store_true",
        help="Require the current project lock to match the source closure",
    )

    # build
    build_parser = subparsers.add_parser("build", help="Build a .thirsty project")
    build_parser.add_argument(
        "--target",
        choices=[
            "llvm-ir",
            "llvm-obj",
            "llvm-exe",
            "llvm-asm",
            "llvm-jit",
            "js",
            "wasm-pyodide",
        ],
        default="js",
        help="Build target",
    )
    build_parser.add_argument(
        "--emit-manifest", action="store_true", help="Emit governance manifest"
    )
    build_parser.add_argument(
        "--allow-governance-loss",
        action="store_true",
        help="Acknowledge unavailable host governance in the build target; always emits a disclosure manifest",
    )
    build_parser.add_argument(
        "--policy",
        type=str,
        help="Path to a .tarl policy file to bind into the emitted manifest",
    )
    build_parser.add_argument(
        "--context-schema",
        type=str,
        metavar="FILE",
        help="Explicit TARL context schema JSON for the manifest and any governed Node build",
    )
    build_parser.add_argument(
        "--locked", action="store_true", help="Bind the Node build to the project lock"
    )
    build_parser.add_argument(
        "--artifact-signing-key",
        type=Path,
        metavar="FILE",
        help="Sign the governed Node output with a private artifact-signer key",
    )
    build_parser.add_argument("file", nargs="?", help="Entry point .thirsty file")

    js_verify = subparsers.add_parser(
        "verify-js", help="Authenticate a signed Node artifact without executing it"
    )
    js_verify.add_argument("file", type=Path, help="Compiled .js artifact")
    _add_node_release_options(js_verify, required=True)

    node_release = subparsers.add_parser(
        "node-release", help="Manage the operator's active signed Node release"
    )
    release_actions = node_release.add_subparsers(dest="release_action", required=True)
    initialize = release_actions.add_parser("init", help="Create a release channel")
    inspect_release = release_actions.add_parser(
        "status", help="Inspect active approval"
    )
    approve = release_actions.add_parser(
        "approve", help="Activate a signed Node release"
    )
    suspend = release_actions.add_parser(
        "suspend", help="Stop new launches through the release channel"
    )
    resume = release_actions.add_parser(
        "resume", help="Explicitly reenable the channel with a reviewed signed release"
    )
    for action in (initialize, inspect_release, approve, suspend, resume):
        action.add_argument("store", type=Path, metavar="FILE")
        action.add_argument("--channel", required=True, metavar="NAME")
    initialize.add_argument(
        "--artifact-key-file", required=True, type=Path, metavar="FILE"
    )
    suspend.add_argument("--reason", required=True)
    suspend.add_argument("--previous", type=int, metavar="GENERATION")
    for activation in (approve, resume):
        activation.add_argument("artifact", type=Path)
        activation.add_argument(
            "--previous", required=True, type=int, metavar="GENERATION"
        )
        activation.add_argument("--sha256", required=True, metavar="DIGEST")
        activation.add_argument("--restore", type=int, metavar="GENERATION")

    js_runner = subparsers.add_parser("run-js", help="Run a policy-bound Node.js build")
    js_runner.add_argument(
        "file", help="Compiled .js artifact with its adjacent .thirsty source"
    )
    js_runner.add_argument(
        "--debug", action="store_true", help="Pause at guest statements"
    )
    js_runner.add_argument(
        "--debug-commands",
        type=Path,
        metavar="FILE",
        help="Read debugger commands from a separate UTF-8 file",
    )
    js_runner.add_argument(
        "--policy", required=True, help="Host-selected policy used for this build"
    )
    js_runner.add_argument(
        "--context-schema",
        metavar="FILE",
        help="Explicit TARL context schema used to build this artifact",
    )
    js_runner.add_argument(
        "--authority",
        help="Host-asserted subject for ordinary Node runs, or expected signed shield subject",
    )
    js_runner.add_argument(
        "--authority-token", metavar="FILE", help="Signed shield authority claim"
    )
    js_runner.add_argument(
        "--authority-key-file",
        action="append",
        metavar="FILE",
        help="Trusted shield issuer public key file",
    )
    js_runner.add_argument(
        "--shield-run-id", metavar="ID", help="Enable independent stop for a shield run"
    )
    js_runner.add_argument(
        "--shield-generation",
        metavar="ID",
        help="Bind dispatch to the active shield generation",
    )
    js_runner.add_argument(
        "--audit-db",
        type=Path,
        metavar="FILE",
        help="Archive ordinary Node policy decisions outside the launch directory",
    )
    js_runner.add_argument(
        "--require-audit",
        action="store_true",
        help="Require --audit-db and deny effects when evidence cannot be persisted",
    )

    js_runner.add_argument(
        "--locked",
        action="store_true",
        help="Require the build's verified project lock",
    )
    _add_node_release_options(js_runner)
    _add_execution_limit_options(js_runner, node=True)
    for launcher in (run_parser, js_runner):
        launcher.add_argument(
            "--shield-supervisor",
            metavar="NAME",
            help="Host-selected shield report supervisor",
        )

    shield_stop = subparsers.add_parser(
        "shield-stop", help="Stop new dispatches for a shield run"
    )
    shield_stop.add_argument("run_id", metavar="ID", help="Host-selected shield run ID")

    shield_renew = subparsers.add_parser(
        "shield-renew", help="Register or replace the active generation of a shield run"
    )
    shield_renew.add_argument("run_id", metavar="RUN_ID")
    shield_renew.add_argument("generation", metavar="GENERATION")
    shield_renew.add_argument(
        "--previous", metavar="GENERATION", help="Expected active generation"
    )

    shield_renew.add_argument(
        "--audit-db",
        metavar="FILE",
        help="Require durable shield audit in this archive",
    )

    shield_report = subparsers.add_parser(
        "shield-report", help="Report durable shield audit and stop status"
    )
    shield_report.add_argument("run_id", metavar="RUN_ID")

    shield_inbox = subparsers.add_parser(
        "shield-inbox", help="Read a supervisor's shield review inbox"
    )
    shield_inbox.add_argument("supervisor")
    shield_inbox.add_argument("--limit", type=int, default=32)
    shield_ack = subparsers.add_parser(
        "shield-ack", help="Acknowledge a shield incident report"
    )
    shield_ack.add_argument("supervisor")
    shield_ack.add_argument("report_id")

    # prove
    prove_parser = subparsers.add_parser(
        "prove", help="Emit static proof-obligation report without executing effects"
    )
    prove_parser.add_argument("file", help="Path to .thirsty file")
    prove_parser.add_argument(
        "--policy", required=True, type=str, help="Path to the .tarl policy file"
    )
    prove_parser.add_argument(
        "--context-schema",
        type=str,
        metavar="FILE",
        help="Path to an explicit context schema JSON file",
    )
    prove_parser.add_argument(
        "--emit-manifest",
        action="store_true",
        help="Write <program>.proof-obligations.json as well as stdout",
    )

    # explain-denial
    explain_parser = subparsers.add_parser(
        "explain-denial",
        help="Explain missing policy/context/authority/proof conditions",
    )
    explain_parser.add_argument("file", help="Path to .thirsty file")
    explain_parser.add_argument(
        "--policy", type=str, help="Path to a .tarl policy file"
    )
    explain_parser.add_argument(
        "--context-schema",
        type=str,
        metavar="FILE",
        help="Path to an explicit context schema JSON file",
    )

    # govern
    govern_parser = subparsers.add_parser("govern", help="Governance operations")
    govern_parser.add_argument("file", nargs="?", help="Path to .thirsty file")
    govern_parser.add_argument(
        "--report", action="store_true", help="Generate governance report"
    )
    govern_parser.add_argument(
        "--auto-tarl", action="store_true", help="Auto-generate T.A.R.L. policy"
    )
    govern_parser.add_argument(
        "--enforce", action="store_true", help="Exit 1 if any function gets DENY"
    )

    # add
    add_parser = subparsers.add_parser("add", help="Add a dependency")
    add_parser.add_argument(
        "package", help="Package name with optional version (e.g., pkg@1.0)"
    )

    # audit
    audit_parser = subparsers.add_parser(
        "audit", help="Audit dependencies for integrity"
    )
    audit_parser.add_argument(
        "--fix", action="store_true", help="Attempt to fix issues"
    )

    # lock
    lock_parser = subparsers.add_parser("lock", help="Generate lockfile")
    lock_parser.add_argument(
        "--update", action="store_true", help="Update existing lockfile"
    )

    package_sign = subparsers.add_parser(
        "package-sign", help="Sign a catalog release for a pinned package publisher"
    )
    package_sign.add_argument("catalog", type=Path)
    package_sign.add_argument("name")
    package_sign.add_argument("version")
    package_sign.add_argument("--key-file", type=Path, required=True)

    package_fetch = subparsers.add_parser(
        "package-fetch", help="Acquire signed package sources from an HTTPS mirror"
    )
    package_fetch.add_argument("origin", help="HTTPS origin and optional path prefix")
    package_fetch.add_argument(
        "--ca-file", type=Path, help="Explicit CA for the package mirror"
    )

    perimeter_parser = subparsers.add_parser(
        "perimeter", help="Serve a local Chimera catalog session over JSON lines"
    )
    perimeter_parser.add_argument(
        "--policy", type=Path, help="Host-selected TARL catalog policy"
    )

    binary_verify_parser = subparsers.add_parser(
        "verify-binary-admission",
        help="Verify historical binary call admission against a trusted TARL checkpoint",
    )
    binary_verify_parser.add_argument("--audit-db", required=True, type=Path)
    binary_verify_parser.add_argument(
        "--checkpoint",
        required=True,
        type=Path,
        help="Independently retained TARL checkpoint",
    )
    binary_verify_parser.add_argument(
        "--checkpoint-key", type=Path, help="Trusted audit-checkpoint public key"
    )
    binary_verify_parser.add_argument(
        "--archive-id", help="Expected identifier of the signed archive"
    )
    binary_verify_parser.add_argument("--run-id", required=True)
    binary_verify_parser.add_argument("--policy", required=True, type=Path)
    binary_verify_parser.add_argument(
        "--call",
        required=True,
        type=Path,
        help="JSON with the action, authority, arguments and optional tuple_paths",
    )
    binary_verify_parser.add_argument(
        "--binary",
        required=True,
        nargs=2,
        action="append",
        metavar=("POINTER", "PATH"),
        help="Bind a null argument slot selected by JSON Pointer to a local binary file",
    )
    binary_verify_parser.add_argument(
        "--ed25519-key-file",
        action="append",
        type=Path,
        default=[],
        help="Trusted TARL public key file for an archived Ed25519 signature",
    )

    # doctor
    doctor_parser = subparsers.add_parser("doctor", help="Project health check")
    doctor_parser.add_argument(
        "--fix", action="store_true", help="Attempt to fix issues"
    )

    # lsp
    lsp_parser = subparsers.add_parser("lsp", help="Start LSP server")
    lsp_parser.add_argument("--stdio", action="store_true", help="Use stdio mode")
    lsp_parser.add_argument("--port", type=int, help="TARL TCP port (default 9898)")
    lsp_parser.add_argument(
        "--language",
        choices=("tarl", "thirsty"),
        default="tarl",
        help="Serve TARL policies (default) or Thirsty source over stdio",
    )

    # docs
    docs_parser = subparsers.add_parser("docs", help="Generate documentation")
    docs_parser.add_argument("--output-dir", default="./docs", help="Output directory")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return

    try:
        if args.command == "run":
            cmd_run(args)
        elif args.command == "contain":
            cmd_contain(args)
        elif args.command == "repl":
            cmd_repl(args)
        elif args.command == "fmt":
            cmd_fmt(args)
        elif args.command == "new":
            cmd_new(args)
        elif args.command == "check":
            cmd_check(args)
        elif args.command == "build":
            cmd_build(args)
        elif args.command == "run-js":
            cmd_run_js(args)
        elif args.command == "verify-js":
            cmd_verify_js(args)
        elif args.command == "node-release":
            cmd_node_release(args)
        elif args.command == "shield-stop":
            cmd_shield_stop(args)
        elif args.command == "shield-renew":
            cmd_shield_renew(args)
        elif args.command == "shield-report":
            cmd_shield_report(args)
        elif args.command in {"shield-inbox", "shield-ack"}:
            cmd_shield_inbox(args)
        elif args.command == "prove":
            cmd_prove(args)
        elif args.command == "explain-denial":
            cmd_explain_denial(args)
        elif args.command == "govern":
            cmd_govern(args)
        elif args.command == "add":
            cmd_add(args)
        elif args.command == "audit":
            cmd_audit(args)
        elif args.command == "lock":
            cmd_lock(args)
        elif args.command == "package-sign":
            cmd_package_sign(args)
        elif args.command == "package-fetch":
            cmd_package_fetch(args)
        elif args.command == "perimeter":
            cmd_perimeter(args)
        elif args.command == "verify-binary-admission":
            cmd_verify_binary_admission(args)
        elif args.command == "doctor":
            cmd_doctor(args)
        elif args.command == "lsp":
            cmd_lsp(args)
        elif args.command == "docs":
            cmd_docs(args)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        if os.environ.get("THIRSTY_DEBUG"):
            traceback.print_exc()
        sys.exit(1)


def cmd_verify_binary_admission(args):
    from utf.thirsty_lang.binary_verification import verify_binary_admission

    result = verify_binary_admission(
        audit_db=args.audit_db,
        checkpoint=args.checkpoint,
        run_id=args.run_id,
        policy=args.policy,
        call=args.call,
        files=[(pointer, Path(path)) for pointer, path in args.binary],
        ed25519_key_files=tuple(args.ed25519_key_file),
        checkpoint_key=args.checkpoint_key,
        archive_id=args.archive_id,
    )
    print(json.dumps(result, indent=2))


def cmd_perimeter(args):
    """Serve one bounded-frame session on stdin and stdout."""
    from utf.tarl.broker import CapabilityBroker
    from utf.tarl.core import PolicyParser
    from utf.tarl.runtime import TarlRuntime
    from utf.thirsty_lang.chimera import (
        MAX_FRAME_BYTES,
        CatalogRequestError,
        ChimeraSession,
        catalog_policy,
        decode_frame,
    )

    policy = (
        PolicyParser.parse(args.policy.read_text(encoding="utf-8"))
        if args.policy is not None
        else catalog_policy()
    )
    runtime = TarlRuntime(policy)
    try:
        session = ChimeraSession(CapabilityBroker(runtime, authority="catalog-reader"))
        while not session.revealed:
            line = sys.stdin.buffer.readline(MAX_FRAME_BYTES + 2)
            if not line:
                break
            frame = line.removesuffix(b"\n").removesuffix(b"\r")
            if len(frame) > MAX_FRAME_BYTES:
                raise ValueError("catalog frame exceeds byte limit")
            try:
                request = decode_frame(frame)
            except CatalogRequestError as exc:
                print(
                    json.dumps({"status": "invalid", "message": str(exc)}), flush=True
                )
                continue
            print(json.dumps(session.handle(request)), flush=True)
    finally:
        runtime.shutdown()


def _lex_parse_check(
    file_path: str, mode: str | None = None, effect_warnings: bool = False
):
    """Lex, parse and check a source file."""

    return _check_source(
        read_source_text(file_path), mode=mode, effect_warnings=effect_warnings
    )


def _check_source(source, *, mode=None, effect_warnings=False):
    """Check decoded text using the same newlines as an ordinary source read."""
    from utf.thirsty_lang.checker import check_ast

    ast, errors, source = _parse_source(source)
    errors.extend(check_ast(ast, effect_warnings=effect_warnings, mode=mode))
    return ast, errors, source


def _parse_source(source):
    from utf.thirsty_lang.frontend import parse_source

    ast, errors, source, _ = parse_source(source)
    return ast, errors, source


def cmd_check(args) -> None:
    """Check the local source closure as data with the portable path rules."""
    from utf.thirsty_lang.js_modules import (
        check_source_types,
        compile_source_closure,
        read_locked_source,
    )

    if args.file.suffix != ".thirsty":
        raise ValueError("check requires a .thirsty source file")
    lock = _node_project_lock(args.locked)
    entry = args.file if lock is None else (lock.root / args.file).resolve()
    text = read_source_text(entry) if lock is None else read_locked_source(entry, lock)
    program, diagnostics, source = _parse_source(text)
    if diagnostics:
        locations = source.splitlines()
        for item in diagnostics:
            line, column = item.span[:2]
            print(f"{entry}:{line}:{column}: {item.format(locations)}", file=sys.stderr)
        sys.exit(1)
    _, modules = compile_source_closure(entry, program, _parse_source, lock=lock)
    check_source_types(modules)
    print(f"Checked {len(modules)} source module(s).")


def _read_signed_authority(args):
    """Verify the host-selected token against its trusted issuer keys."""
    token_path = getattr(args, "authority_token", None)
    if token_path:
        from utf.tarl.authority import AuthorityClaim, AuthorityVerifier

        if not os.path.isfile(token_path):
            print(f"Error: authority token not found: {token_path}", file=sys.stderr)
            sys.exit(1)
        verifier = AuthorityVerifier()
        for spec in getattr(args, "authority_key", None) or []:
            kid, _, hexkey = spec.partition(":")
            try:
                verifier.add_ed25519_key(kid, bytes.fromhex(hexkey))
            except ValueError as e:
                print(f"Error: invalid --authority-key {spec!r}: {e}", file=sys.stderr)
                sys.exit(1)
        for key_path in getattr(args, "authority_key_file", None) or []:
            from utf.tarl import keystore

            try:
                kf = keystore.load(key_path)
                if kf.role != keystore.ROLE_AUTHORITY_ISSUER:
                    raise ValueError("expected an authority-issuer key")
                verifier.add_ed25519_key(kf.key_id, kf.public_bytes())
            except (OSError, ValueError) as e:
                print(
                    f"Error: invalid --authority-key-file {key_path!r}: {e}",
                    file=sys.stderr,
                )
                sys.exit(1)
        with open(token_path, encoding="utf-8") as tf:
            claim = AuthorityClaim.from_json(tf.read())
        auth_result = verifier.verify(claim)
        if not auth_result.valid:
            print(
                f"Error: authority token rejected: {auth_result.reason}",
                file=sys.stderr,
            )
            sys.exit(1)
        return auth_result.authority
    return None


def _check_shield_subject(subject, signed):
    from utf.thirsty_lang.shield import ShieldDenied

    if subject is not None and (signed is None or subject != signed.subject):
        raise ShieldDenied("shield requires a matching signed subject")


def cmd_contain(args):
    """Apply kernel resource limits around a child CLI run."""
    from utf.thirsty_lang.contained_run import ProcessDeadlineExceeded, run_contained

    arguments = args.run_arguments
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    try:
        status = run_contained(
            arguments, memory_bytes=args.memory_bytes, wall_seconds=args.wall_seconds
        )
    except ProcessDeadlineExceeded as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(124)
    except KeyboardInterrupt:
        print("Error: execution stopped: operator interrupted contained run", file=sys.stderr)
        sys.exit(130)
    sys.exit(status)


def cmd_run(args):
    """Execute a .thirsty file."""
    with ExitStack() as resources:
        return _cmd_run(args, resources)


def _cmd_run(args, resources):
    from utf.thirsty_lang.checker import check_ast
    from utf.thirsty_lang.diagnostics import DiagnosticBundle
    from utf.thirsty_lang.interpreter import GovernanceViolation, Interpreter
    from utf.thirsty_lang.lexer import Lexer
    from utf.thirsty_lang.module_system import LockedImports
    from utf.thirsty_lang.parser import Parser
    from utf.thirsty_lang.shield import ShieldDenied, ShieldRun
    from utf.thirsty_lang.stdin_input import governed_stdin

    unsafe_core = getattr(args, "unsafe_core", False)
    run_id = getattr(args, "shield_run_id", None)
    generation = getattr(args, "shield_generation", None)
    if generation is not None and run_id is None:
        print(
            "Governance denied: --shield-generation requires --shield-run-id",
            file=sys.stderr,
        )
        sys.exit(2)
    report_supervisor = _shield_report_supervisor(args, generation)
    debug_commands = getattr(args, "debug_commands", None)
    debug_requested = bool(getattr(args, "debug", False) or debug_commands)
    execution_limits = _execution_limits(args)
    security_options = (
        "locked",
        "policy",
        "context_schema",
        "authority",
        "authority_token",
        "authority_key",
        "authority_key_file",
        "sign_proofs",
        "sign_proofs_file",
        "hardened",
        "audit_db",
        "require_audit",
        "shield_run_id",
        "shield_generation",
        "shield_supervisor",
        "path_guard_root",
    )
    if unsafe_core and (
        any(
            value is not None and value is not False
            for value in (getattr(args, name, None) for name in security_options)
        )
        or args.thirst_level == "governed"
    ):
        print(
            "Error: --unsafe-core cannot be combined with governance or security controls",
            file=sys.stderr,
        )
        sys.exit(1)
    if unsafe_core:
        print(
            "Warning: --unsafe-core permits ungoverned compatibility execution",
            file=sys.stderr,
        )

    locked_imports = None
    if getattr(args, "locked", False):
        if args.demo:
            print("Error: --locked requires a project source file", file=sys.stderr)
            sys.exit(1)
        try:
            locked_imports = LockedImports(os.getcwd())
        except (OSError, ValueError, ImportError) as exc:
            print(f"Error: lockfile validation failed: {exc}", file=sys.stderr)
            sys.exit(1)

    if args.demo:
        source = """module hello: governed

glass greet(name: String) {
    return "hello, " + name + "!"
}

drink main = "thirsty world"
drink result = greet(main)
result
"""
        file_path = "<demo>"
    else:
        file_path = args.file
        if not file_path:
            print("Error: run requires a source file or --demo", file=sys.stderr)
            sys.exit(1)
        if file_path.endswith(".thirstofgods"):
            restrictions = (
                "max_steps",
                "timeout_seconds",
                "max_call_depth",
                "max_stdout_bytes",
                "max_stdin_bytes",
                "max_comprehension_entries",
                "max_total_comprehension_entries",
                "max_total_sequence_units",
                "max_file_input_bytes",
                "max_file_output_bytes",
                "max_network_operations",
                "max_network_input_bytes",
                "max_integer_bits",
                "policy",
                "context_schema",
                "authority",
                "authority_token",
                "authority_key",
                "authority_key_file",
                "sign_proofs",
                "sign_proofs_file",
                "hardened",
                "audit_db",
                "require_audit",
                "shield_run_id",
                "shield_generation",
                "shield_supervisor",
                "path_guard_root",
            )
            if (
                locked_imports is not None
                or any(
                    value is not None and value is not False
                    for value in (getattr(args, name, None) for name in restrictions)
                )
                or args.thirst_level is not None
                or unsafe_core
                or debug_requested
            ):
                print(
                    "Error: restricted runs of .thirstofgods must use the Thirsty-Lang entry point after explicit conversion",
                    file=sys.stderr,
                )
                sys.exit(1)
            from utf.thirst_of_gods.cli import run as gods_run

            gods_run(file_path)
            return
        if not os.path.exists(file_path):
            print(f"Error: File not found: {file_path}", file=sys.stderr)
            sys.exit(1)
        try:
            if locked_imports is not None:
                locked_imports.check_source_route(None, Path(file_path).resolve())
                source = locked_imports.read_source(file_path)
            else:
                source = read_source_text(file_path)
        except (OSError, UnicodeError, ValueError, ImportError) as exc:
            print(f"Error: cannot load source: {exc}", file=sys.stderr)
            sys.exit(1)

    lexer = Lexer(source)
    tokens = lexer.lex()

    parser = Parser(tokens)
    ast = parser.parse()

    # Check errors
    errors = parser.errors.copy()
    errors.extend(check_ast(ast, mode=args.thirst_level, allow_ungoverned=unsafe_core))

    if errors:
        bundle = DiagnosticBundle(errors)
        print(bundle.format_all(), file=sys.stderr)
        sys.exit(1)

    shield = module_shield(ast)
    if shield is not None:
        if debug_requested:
            raise ValueError("The source debugger requires a non-shield module")
        for name in (
            "max_stdout_bytes",
            "max_stdin_bytes",
            "max_comprehension_entries",
            "max_total_comprehension_entries",
            "max_total_sequence_units",
            "max_file_input_bytes",
            "max_file_output_bytes",
            "max_network_operations",
            "max_network_input_bytes",
            "max_integer_bits",
        ):
            if getattr(args, name, None) is not None:
                option = name.replace("_", "-")
                raise ValueError(f"--{option} requires a non-shield module")
    if run_id is not None and shield is None:
        print(
            "Governance denied: --shield-run-id requires a shield module",
            file=sys.stderr,
        )
        sys.exit(2)

    debugger = None
    if debug_requested:
        from utf.thirsty_lang.source_debugger import (
            SourceDebugger,
            open_console,
            read_commands,
        )

        commands = resources.enter_context(
            read_commands(debug_commands)
            if debug_commands is not None
            else open_console()
        )
        debugger = SourceDebugger(
            commands, sys.stderr, interactive=debug_commands is None
        )
    interpreter = Interpreter(
        opt_level=args.opt,
        debug_mode=args.trace,
        allow_ungoverned=unsafe_core,
        execution_limits=execution_limits,
        debugger=debugger,
    )
    resources.callback(interpreter.close)
    path_roots = getattr(args, "path_guard_root", None)
    if path_roots:
        if any(not root or not Path(root).is_dir() for root in path_roots):
            print(
                "Error: each --path-guard-root must be an existing directory",
                file=sys.stderr,
            )
            sys.exit(1)
        interpreter.set_path_guard(path_roots)
    if not args.demo:
        entry_path = Path(file_path).resolve()
        interpreter.source_directory = entry_path.parent
        interpreter._diagnostic_paths = (entry_path,)
        if locked_imports is not None and locked_imports.catalog is not None:
            interpreter._import_stack = (entry_path,)
    if locked_imports is not None:
        interpreter.set_locked(locked_imports)
        print(
            "Lockfile verified. Content integrity checks enabled.",
            file=sys.stderr if shield is not None else sys.stdout,
        )

    # Governance wiring: bind the authority tag into the governance context,
    # and route governed calls through a TARL policy engine when --policy
    # supplies a .tarl file.
    authority = getattr(args, "authority", None)
    if authority:
        interpreter.set_authority(authority)
    policy_path = getattr(args, "policy", None)
    runtime = None
    if policy_path:
        if not os.path.isfile(policy_path):
            print(f"Error: policy file not found: {policy_path}", file=sys.stderr)
            sys.exit(1)
        from utf.tarl.core import PolicyParser
        from utf.tarl.runtime import TarlRuntime

        with open(policy_path, encoding="utf-8") as pf:
            policy = PolicyParser.parse(pf.read())
        launch_binding = None
        if shield is None and getattr(args, "audit_db", None):
            from utf.tarl.launch_binding import LaunchBinding
            from utf.thirsty_lang.package_manager import (
                content_integrity,
                runtime_integrity,
            )

            launch_binding = LaunchBinding.new(
                "reference",
                runtime_integrity(),
                entry=content_integrity(source.encode("utf-8")),
                lock=locked_imports.fingerprint if locked_imports is not None else None,
            )
        runtime = TarlRuntime(policy, launch_binding=launch_binding)
        resources.callback(runtime.shutdown)
        schema_path = getattr(args, "context_schema", None)
        if schema_path:
            if not os.path.isfile(schema_path):
                print(
                    f"Error: context schema file not found: {schema_path}",
                    file=sys.stderr,
                )
                sys.exit(1)
            from utf.thirsty_lang.proof_obligations import (
                load_explicit_context_schema,
            )

            try:
                described_schema = load_explicit_context_schema(schema_path)
                runtime.set_context_schema(
                    ContextSchema.from_dict(described_schema.to_dict())
                )
            except (OSError, ValueError) as exc:
                print(f"Error: invalid context schema: {exc}", file=sys.stderr)
                sys.exit(1)
        interpreter.attach_tarl(runtime)
        # A policy with no authority tag still needs a context to evaluate.
        if authority is None:
            interpreter.set_authority("")
    elif getattr(args, "context_schema", None):
        print("Error: --context-schema requires --policy", file=sys.stderr)
        sys.exit(1)

    signed = _read_signed_authority(args)
    if signed is not None:
        interpreter.set_verified_authority(signed)

    # Proof signing: give the runtime an Ed25519 key so decision proofs are
    # non-repudiable (required by hardened mode).
    sign_spec = getattr(args, "sign_proofs", None)
    sign_file = getattr(args, "sign_proofs_file", None)
    if sign_file and runtime is not None:
        from utf.tarl import keystore

        try:
            kf = keystore.load(sign_file)
            if kf.role != keystore.ROLE_PROOF_SIGNER:
                raise ValueError("expected a proof-signer key")
            runtime.set_ed25519_signing_key(kf.key_id, kf.private_bytes())
        except (OSError, ValueError) as e:
            print(
                f"Error: invalid --sign-proofs-file {sign_file!r}: {e}", file=sys.stderr
            )
            sys.exit(1)
    elif sign_spec and runtime is not None:
        kid, _, hexseed = sign_spec.partition(":")
        try:
            runtime.set_ed25519_signing_key(kid, bytes.fromhex(hexseed))
        except ValueError as e:
            print(f"Error: invalid --sign-proofs key: {e}", file=sys.stderr)
            sys.exit(1)

    if getattr(args, "hardened", False):
        interpreter.set_hardened(True)

    audit_path = getattr(args, "audit_db", None)
    require_audit = getattr(args, "require_audit", False)
    if (audit_path or require_audit or sign_file or sign_spec) and runtime is None:
        print(
            "Error: audit and proof-signing options require --policy", file=sys.stderr
        )
        sys.exit(1)
    if require_audit and not audit_path:
        print("Error: --require-audit requires --audit-db", file=sys.stderr)
        sys.exit(1)
    _, governance_required = resolve_execution_mode(
        ast.header.mode if ast.header else None,
        args.thirst_level,
        allow_ungoverned=unsafe_core,
    )
    if require_audit and not governance_required:
        print("Error: --require-audit requires a governed module", file=sys.stderr)
        sys.exit(1)
    archive = None
    if audit_path and runtime is not None:
        from utf.tarl.archive import TarlAuditArchive

        try:
            if shield is not None:
                from utf.thirsty_lang.shield import _audit_path, _state_directory

                audit_path = _audit_path(audit_path, _state_directory(None))
            archive = TarlAuditArchive(audit_path)
            resources.callback(archive.close)
        except Exception as exc:
            print(f"Error: audit archive unavailable: {exc}", file=sys.stderr)
            sys.exit(1)
        runtime.set_archive(archive).set_require_audit(require_audit)

    try:
        if shield is not None:
            _check_shield_subject(authority, signed)
            with ShieldRun(
                source,
                shield.span[:2],
                signed,
                sys.stdout.buffer,
                run_id=run_id,
                generation=generation,
                report_supervisor=report_supervisor,
            ) as run:
                interpreter.interpret_shield(source, run, mode=args.thirst_level)
            return
        if governance_required:
            resources.enter_context(governed_stdin())
        result = interpreter.interpret(ast, mode=args.thirst_level)
        if result is not None and (args.demo or not governance_required):
            print(result)
    except ShieldDenied as e:
        print(f"Governance denied: {e}", file=sys.stderr)
        sys.exit(2)
    except GovernanceViolation as e:
        print(f"governance denied: {e.name}: {e.reason}", file=sys.stderr)
        if e.proof is not None:
            print(
                f"  proof: verdict={e.proof.verdict} policy={e.proof.policy_hash}",
                file=sys.stderr,
            )
        sys.exit(2)
    except Exception as e:
        if args.release:
            print(f"Error: {e}", file=sys.stderr)
        else:
            print(f"Runtime Error: {e}", file=sys.stderr)
        if args.trace:
            traceback.print_exc()
        elif location := runtime_location(e):
            print(f"  {location}", file=sys.stderr)
        sys.exit(1)


def cmd_repl(args):
    """Start an interactive REPL."""
    with ExitStack() as resources:
        return _cmd_repl(args, resources)


def _cmd_repl(args, resources):
    from utf.thirsty_lang.ast import Program, Stmt
    from utf.thirsty_lang.checker import check_ast
    from utf.thirsty_lang.interpreter import Environment, Interpreter
    from utf.thirsty_lang.lexer import Lexer
    from utf.thirsty_lang.parser import Parser

    debug_enabled = args.trace or os.environ.get("THIRSTY_DEBUG") == "1"
    execution_limits = _execution_limits(args)

    unsafe_core = getattr(args, "unsafe_core", False)
    if unsafe_core and args.thirst_level == "governed":
        print(
            "Error: --unsafe-core cannot be combined with governed execution",
            file=sys.stderr,
        )
        sys.exit(1)
    mode, governance_required = resolve_execution_mode(
        mode=args.thirst_level, allow_ungoverned=unsafe_core
    )
    if unsafe_core:
        print(
            "Warning: --unsafe-core permits ungoverned compatibility execution",
            file=sys.stderr,
        )
    print(
        f"Thirsty-Lang REPL (mode: {mode}, governance: {'required' if governance_required else 'disabled'}, opt={args.opt})"
    )
    print("Type 'exit' to quit, 'help' for commands, '.clear' to reset state.")
    print()

    interpreter = Interpreter(
        opt_level=args.opt,
        debug_mode=debug_enabled,
        allow_ungoverned=unsafe_core,
        execution_limits=execution_limits,
    )
    resources.callback(interpreter.close)
    source_buffer = ""
    checked_statements: list[Stmt] = []
    session_header = None
    pending = False
    needs_reset = False

    while True:
        try:
            if not pending:
                line = input(">>> ")
            else:
                line = input("... ")

            if line.lower() in ("exit", "quit"):
                break
            if line.lower() == "help":
                print("Commands: exit, help, .clear")
                print("Thirsty-Lang expressions and statements")
                continue
            if line.strip() == ".clear":
                interpreter.env = Environment()
                interpreter._register_builtins()
                source_buffer = ""
                checked_statements = []
                session_header = None
                pending = False
                needs_reset = False
                print("State cleared.")
                continue
            if needs_reset:
                print(
                    "Use .clear before executing more input after a failed submission."
                )
                continue
            if line.strip() == "" and not pending:
                continue

            source_buffer += line + "\n"

            # Try to lex/parse the accumulated input
            lexer = Lexer(source_buffer)
            tokens = lexer.lex()
            parser = Parser(tokens)
            try:
                ast = parser.parse()
            except Exception as exc:
                print(f"Parse error: {exc}")
                source_buffer = ""
                pending = False
                continue

            if session_header is not None and ast.header is not None:
                print(
                    "A module header is already active; use .clear to start another module."
                )
                source_buffer = ""
                pending = False
                continue
            if ast.header is None:
                ast.header = session_header
            checking_ast = Program(
                [*checked_statements, *ast.stmts],
                header=ast.header,
                span=ast.span,
                parse_failed=ast.parse_failed,
            )

            errors = parser.errors.copy()
            errors.extend(
                check_ast(
                    checking_ast, mode=args.thirst_level, allow_ungoverned=unsafe_core
                )
            )

            if errors:
                needs_more = (
                    not lexer.errors
                    and bool(parser.errors)
                    and all(
                        "eof" in str(error.message).lower()
                        or "unexpected end" in str(error.message).lower()
                        for error in parser.errors
                    )
                )
                if needs_more:
                    pending = True
                    continue
                for e in errors:
                    print(f"  {e.code}: {e.message}")
                source_buffer = ""
                pending = False
                continue

            pending = False
            try:
                result = interpreter.interpret(ast, mode=args.thirst_level)
                if result is not None:
                    print(result)
                checked_statements.extend(ast.stmts)
                session_header = ast.header
                source_buffer = ""
            except Exception as e:
                print(f"Error: {e}")
                if debug_enabled:
                    import traceback

                    traceback.print_exc()
                elif location := runtime_location(e):
                    print(f"  {location}", file=sys.stderr)
                source_buffer = ""
                needs_reset = True
                print(
                    "Execution failed; partial effects or state may remain. "
                    "Use .clear before continuing."
                )

        except (EOFError, KeyboardInterrupt):
            print()
            break
        except Exception as e:
            print(f"Error: {e}")
            if debug_enabled:
                import traceback

                traceback.print_exc()
            source_buffer = ""
            pending = False


def cmd_fmt(args):
    """Format .thirsty files."""
    from utf.thirsty_lang.formatter import FormatSafetyError, format_source

    missing = False
    for file_path in args.files:
        try:
            source = read_source_text(file_path)
        except FileNotFoundError:
            print(f"Error: File not found: {file_path}", file=sys.stderr)
            missing = True
            continue

        try:
            formatted = format_source(source)
        except FormatSafetyError as error:
            print(f"Error: {file_path}: {error}", file=sys.stderr)
            sys.exit(1)

        if args.check:
            if source.strip() != formatted.strip():
                print(f"{file_path}: would reformat")
                sys.exit(1)
        else:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(formatted)
            print(f"Formatted: {file_path}")
    if missing:
        sys.exit(1)


def cmd_new(args):
    """Scaffold a new Thirsty-Lang project."""
    from utf.thirsty_lang.package_manager import (
        create_thirsty_lock,
        create_thirsty_toml,
    )

    project_dir = os.path.join(os.getcwd(), args.name)
    if os.path.exists(project_dir):
        print(f"Error: Directory already exists: {project_dir}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(project_dir)
    os.makedirs(os.path.join(project_dir, "src"))
    os.makedirs(os.path.join(project_dir, "tests"))

    # Create main.thirsty
    main_path = os.path.join(project_dir, "src", "main.thirsty")
    with open(main_path, "w", encoding="utf-8") as f:
        f.write(f"""module {args.name}: {args.mode}

glass greet(name: String) {{
    return "hello, " + name + "!"
}}

drink main = greet("thirsty world")
main
""")

    # Create thirsty.toml
    create_thirsty_toml(project_dir, args.name, mode=args.mode)

    # Create thirsty.lock
    create_thirsty_lock(project_dir)

    print(f"Created Thirsty-Lang project: {args.name}")
    print(f"  cd {project_dir}")
    print("  thirsty run src/main.thirsty")


def cmd_build(args):
    """Build a .thirsty project."""
    from utf.thirsty_lang.js_stdin import uses_stdin

    if not args.file:
        # Try to find main.thirsty
        main_path = os.path.join(os.getcwd(), "src", "main.thirsty")
        if os.path.exists(main_path):
            args.file = main_path
        else:
            print(
                "Error: No file specified and no src/main.thirsty found",
                file=sys.stderr,
            )
            sys.exit(1)

    if not os.path.exists(args.file):
        print(f"Error: File not found: {args.file}", file=sys.stderr)
        sys.exit(1)

    target = args.target
    base = os.path.splitext(args.file)[0]

    opt_out = getattr(args, "allow_governance_loss", False)
    locked = getattr(args, "locked", False)
    signing_key = getattr(args, "artifact_signing_key", None)
    if signing_key is not None and (target != "js" or opt_out):
        raise ValueError("--artifact-signing-key requires the policy-bound Node target")
    if locked and (target != "js" or opt_out):
        raise ValueError("--locked build requires the policy-bound Node target")
    lock = _node_project_lock(locked)
    entry, ast, source = _checked_node_entry(
        Path(args.file), lock, check_source_graph=target == "js" and not opt_out
    )
    if module_shield(ast) is not None and (target != "js" or opt_out):
        raise ValueError(
            "a shield requires a policy-bound host that enforces its one-use grant"
        )
    policy_path = getattr(args, "policy", None)
    context_schema_path = getattr(args, "context_schema", None)
    context_schema = None
    described_schema = None
    policy_text = None
    if target == "js" and not opt_out:
        if policy_path is None:
            print(
                "Error: governance is required by default; supply --policy for the Node host",
                file=sys.stderr,
            )
            sys.exit(1)
        if Path(args.file).suffix != ".thirsty":
            raise ValueError("Governed JS requires a .thirsty source file")
        policy_text = _read_optional_policy(policy_path)
        context_schema, described_schema = _node_context_schema(context_schema_path)
        governance_loss = False
    else:
        governance_loss = _authorize_build_governance_loss(target, opt_out)

    # Reject unsupported source before disclosure, then persist the required
    # disclosure before producing an executable artifact or invoking a toolchain.
    compiled_code = ""
    source_root, modules = None, ()
    if target.startswith("llvm-"):
        compiled_code = _transpile_to_llvm_ir(ast)
    elif target == "js":
        if policy_text is not None:
            source_root, modules = _governed_js_sources(entry, ast, lock=lock)
            compiled_code = _compile_governed_js(
                ast,
                source,
                policy_text,
                modules=modules,
                lock_identity=lock.fingerprint if lock is not None else None,
                context_schema=context_schema,
            )
        else:
            compiled_code = _transpile_to_js(ast)
    elif target != "wasm-pyodide":
        raise ValueError(f"Unsupported build target: {target}")
    artifact = Path(base + ".js")
    code = compiled_code.encode("utf-8") if target == "js" else b""
    signature = None
    if signing_key is not None:
        from utf.thirsty_lang.artifact_signature import (
            prepare_signature,
            signature_path,
        )

        for output in (
            artifact,
            signature_path(artifact),
            Path(base + ".manifest.json"),
        ):
            if output.resolve() == signing_key.resolve() or (
                output.is_file() and output.samefile(signing_key)
            ):
                raise ValueError("A signed build output cannot replace its signing key")
        signature = prepare_signature(code, signing_key)
    _emit_manifest(
        ast,
        args.file,
        source=source,
        target=target,
        governance_loss=governance_loss,
        policy_path=policy_path,
        policy_text=policy_text,
        guarded_js=target == "js" and not governance_loss,
        context_schema_path=context_schema_path,
        explicit_schema=described_schema,
        source_root=source_root,
        source_modules=modules,
        lock_identity=lock.fingerprint if lock is not None else None,
        governed_stdin=uses_stdin(compiled_code),
    )

    if target.startswith("llvm-"):
        output_path = _build_llvm(ast, base, target, ir=compiled_code)
        print(f"Built: {output_path}")

    elif target == "js":
        artifact.write_bytes(code)
        if signature is not None:
            from utf.thirsty_lang.artifact_signature import publish_signature

            receipt = publish_signature(artifact, signature)
            print(f"Signature: {receipt}")
        print(f"Built: {artifact}")

    elif target == "wasm-pyodide":
        output_path = _build_pyodide(source, base, allow_ungoverned=governance_loss)
        print(f"Built: {output_path}")


def _selected_release(args) -> "ReleaseChannel | None":
    from utf.thirsty_lang.release_channel import ReleaseChannel

    store = getattr(args, "release_store", None)
    channel = getattr(args, "release_channel", None)
    if (store is None) != (channel is None):
        raise ValueError("--release-store and --release-channel must be used together")
    if store is not None and channel is not None:
        return ReleaseChannel(store, channel)
    return None


def cmd_node_release(args):
    from utf.thirsty_lang.release_channel import ReleaseChannel

    if args.release_action == "init":
        store = ReleaseChannel.initialize(
            args.store, args.channel, args.artifact_key_file
        )
        state = store.status()
    else:
        store = ReleaseChannel(args.store, args.channel)
        if args.release_action == "suspend":
            state = store.suspend(reason=args.reason, previous=args.previous)
        elif args.release_action in {"approve", "resume"}:
            state = store.approve(
                args.artifact,
                previous=args.previous,
                sha256=args.sha256,
                restore=args.restore,
                resume=args.release_action == "resume",
            )
        else:
            state = store.status()
    print(json.dumps(asdict(state), sort_keys=True))


def cmd_verify_js(args):
    """Authenticate a delivered artifact without rebuilding or starting Node."""
    from utf.thirsty_lang.artifact_signature import verify_signature

    if args.file.suffix != ".js":
        raise ValueError("verify-js requires a compiled .js artifact")
    release = _selected_release(args)
    result = (
        asdict(release.verify(args.file))
        if release is not None
        else verify_signature(args.file, args.artifact_key_file)
    )
    print(json.dumps(result, sort_keys=True))


def cmd_run_js(args):
    """Verify the source/policy binding before executing a compiled Node artifact."""
    from utf.thirsty_lang.js_host import _launch_shield, launch_verified
    from utf.thirsty_lang.shield import ShieldDenied, ShieldRun
    from utf.thirsty_lang.shield_node import ShieldTransportError

    artifact = Path(args.file)
    if artifact.suffix != ".js":
        raise ValueError("run-js requires a compiled .js artifact")
    lock = _node_project_lock(getattr(args, "locked", False))
    source, ast, text = _checked_node_entry(
        artifact.with_suffix(".thirsty"), lock, check_source_graph=True
    )
    policy = Path(args.policy).read_text(encoding="utf-8")
    context_schema, _ = _node_context_schema(getattr(args, "context_schema", None))
    source_root, modules = _governed_js_sources(source, ast, lock=lock)
    debug_commands = getattr(args, "debug_commands", None)
    debug_requested = bool(getattr(args, "debug", False) or debug_commands)
    block = module_shield(ast)
    if block is not None and debug_requested:
        raise ValueError("The source debugger requires a non-shield module")
    debug_sites: list[DebugSite] | None = [] if debug_requested else None
    expected = _compile_governed_js(
        ast,
        text,
        policy,
        modules=modules,
        lock_identity=lock.fingerprint if lock is not None else None,
        context_schema=context_schema,
        debug_sites=debug_sites,
    )
    if debug_sites is not None and not modules:
        debug_sites = [
            (row, column, source.name, line, guest_column)
            for row, column, _, line, guest_column in debug_sites
        ]
    artifact_key_file = getattr(args, "artifact_key_file", None)
    release = _selected_release(args)
    run_id = getattr(args, "shield_run_id", None)
    generation = getattr(args, "shield_generation", None)
    audit_db = getattr(args, "audit_db", None)
    require_audit = getattr(args, "require_audit", False)
    if generation is not None and run_id is None:
        print(
            "Governance denied: --shield-generation requires --shield-run-id",
            file=sys.stderr,
        )
        sys.exit(2)
    report_supervisor = _shield_report_supervisor(args, generation)
    if block is not None:
        if audit_db is not None or require_audit:
            raise ValueError(
                "Configure a Node shield audit with shield-renew --audit-db"
            )
        if any(
            getattr(args, option, None) is not None
            for option in (
                "max_steps",
                "max_call_depth",
                "timeout_seconds",
                "max_stdout_bytes",
                "max_stdin_bytes",
                "max_comprehension_entries",
                "max_total_comprehension_entries",
                "max_total_sequence_units",
                "max_file_input_bytes",
                "max_file_output_bytes",
                "max_network_operations",
                "max_network_input_bytes",
                "max_integer_bits",
            )
        ):
            raise ValueError(
                "run-js execution limit options require a non-shield module"
            )
        signed = _read_signed_authority(args)
        try:
            _check_shield_subject(args.authority, signed)
            with ShieldRun(
                text,
                block.span[:2],
                signed,
                sys.stdout.buffer,
                run_id=run_id,
                generation=generation,
                report_supervisor=report_supervisor,
            ) as run:
                status = _launch_shield(
                    artifact,
                    expected,
                    text,
                    block.span[:2],
                    policy,
                    run,
                    context_schema=context_schema,
                    artifact_key_file=artifact_key_file,
                    release=release,
                )
        except ShieldDenied as error:
            print(f"Governance denied: {error}", file=sys.stderr)
            sys.exit(2)
        except ShieldTransportError as error:
            print(f"Node shield transport error: {error}", file=sys.stderr)
            sys.exit(1)
    else:
        if run_id is not None:
            print(
                "Governance denied: --shield-run-id requires a shield module",
                file=sys.stderr,
            )
            sys.exit(2)
        if getattr(args, "authority_token", None) or getattr(
            args, "authority_key_file", None
        ):
            raise ValueError("signed Node credentials require a shield module")
        if not args.authority:
            print("Governance denied: run-js requires --authority", file=sys.stderr)
            sys.exit(2)
        status = launch_verified(
            artifact,
            expected,
            args.authority,
            limits=_execution_limits(args),
            source_root=source_root,
            audit_db=audit_db,
            entry_source=text,
            lock_integrity=lock.fingerprint if lock is not None else None,
            context_schema=context_schema,
            require_audit=require_audit,
            artifact_key_file=artifact_key_file,
            release=release,
            debug_sites=debug_sites,
            debug_commands=debug_commands,
        )
    if status:
        sys.exit(status)


def _shield_report_supervisor(args, generation):
    from utf.thirsty_lang.shield_reports import valid_selector_name

    supervisor = getattr(args, "shield_supervisor", None)
    if supervisor is not None and (
        generation is None or not valid_selector_name(supervisor)
    ):
        print(
            "Governance denied: --shield-supervisor requires a valid name and --shield-generation",
            file=sys.stderr,
        )
        sys.exit(2)
    return supervisor


def cmd_shield_inbox(args):
    from utf.thirsty_lang.shield import (
        ShieldDenied,
        acknowledge_shield_report,
        shield_inbox,
    )

    try:
        if args.command == "shield-ack":
            acknowledge_shield_report(args.supervisor, args.report_id)
        else:
            print(
                json.dumps(
                    shield_inbox(args.supervisor, limit=args.limit), sort_keys=True
                )
            )
    except ShieldDenied as error:
        print(f"Governance denied: {error}", file=sys.stderr)
        sys.exit(2)


def cmd_shield_stop(args):
    from utf.thirsty_lang.shield import ShieldDenied, stop_shield_run

    try:
        stop_shield_run(args.run_id)
    except ShieldDenied as error:
        print(f"Governance denied: {error}", file=sys.stderr)
        sys.exit(2)


def cmd_shield_renew(args):
    from utf.thirsty_lang.shield import ShieldDenied, renew_shield_run

    try:
        renew_shield_run(
            args.run_id, args.generation, previous=args.previous, audit_db=args.audit_db
        )
    except ShieldDenied as error:
        print(f"Governance denied: {error}", file=sys.stderr)
        sys.exit(2)


def cmd_shield_report(args):
    from utf.thirsty_lang.shield import ShieldDenied, shield_audit_report

    try:
        print(json.dumps(shield_audit_report(args.run_id), sort_keys=True))
    except ShieldDenied as error:
        print(f"Governance denied: {error}", file=sys.stderr)
        sys.exit(2)


def _node_project_lock(locked: bool):
    if not locked:
        return None

    from utf.thirsty_lang.module_system import LockedImports

    return LockedImports(os.getcwd())


def _checked_node_entry(path: Path, lock, *, check_source_graph: bool = False):
    if lock is not None:
        path = (lock.root / path).resolve()
    ast, source = _checked_build_source(
        path, lock=lock, check_source_graph=check_source_graph
    )
    return path, ast, source


def _has_local_imports(ast) -> bool:
    from utf.thirsty_lang.package_catalog import is_source_import

    return any(
        isinstance(stmt, ImportStmt) and is_source_import(stmt.module_path)
        for stmt in ast.stmts
    )


def _governed_js_sources(path, ast, *, lock=None):
    from utf.thirsty_lang.js_modules import check_source_types, compile_source_closure

    if not _has_local_imports(ast):
        return None, ()
    source_root, modules = compile_source_closure(
        Path(path), ast, _parse_source, lock=lock
    )
    check_source_types(modules)
    return source_root, modules


def _node_context_schema(
    path: str | None,
) -> tuple[ContextSchema | None, "DerivedContextSchema | None"]:
    """Read one schema snapshot for artifact verification and its manifest."""
    from utf.thirsty_lang.proof_obligations import load_explicit_context_schema

    if path is None:
        return None, None
    if not Path(path).is_file():
        raise ValueError(f"Context schema file not found: {path}")
    described = load_explicit_context_schema(path)
    return ContextSchema.from_dict(described.to_dict()), described


def _compile_governed_js(
    ast,
    source: str,
    policy: str,
    *,
    modules=(),
    lock_identity: str | None = None,
    context_schema: ContextSchema | None = None,
    debug_sites: list[DebugSite] | None = None,
) -> str:
    import hashlib

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    header = f"// Thirsty-Lang source SHA-256: {digest}\n"
    if lock_identity is not None:
        header += f"// Thirsty-Lang project lock: {lock_identity}\n"
    return _transpile_to_js(
        ast,
        policy=policy,
        modules=modules,
        context_schema=context_schema,
        header=header,
        debug_sites=debug_sites,
    )


def _checked_build_source(path, *, lock=None, check_source_graph: bool = False):
    from utf.thirsty_lang.checker import check_ast

    if lock is None:
        text = read_source_text(path)
    else:
        from utf.thirsty_lang.js_modules import read_locked_source

        text = read_locked_source(path, lock)
    ast, diagnostics, source = _parse_source(text)
    if diagnostics or not (check_source_graph and _has_local_imports(ast)):
        diagnostics.extend(check_ast(ast))
    if diagnostics or ast.parse_failed:
        locations = source.splitlines()
        for item in diagnostics:
            line, column = item.span[:2]
            print(f"{path}:{line}:{column}: {item.format(locations)}", file=sys.stderr)
        if not diagnostics:
            print(f"{path}: malformed program", file=sys.stderr)
        sys.exit(1)
    _validate_build_mode(ast)
    return ast, source


def _authorize_build_governance_loss(target: str, allowed: bool) -> bool:
    """Public builders require host consent before emitting ungoverned targets."""
    if not allowed:
        print(
            f"Error: refusing to build to '{target}': governance is required by default; "
            "this target cannot preserve host policy/authority enforcement. "
            "Use --allow-governance-loss to acknowledge the loss and emit a disclosure manifest.",
            file=sys.stderr,
        )
        sys.exit(1)
    print(
        f"Warning: governance loss acknowledged for '{target}'; host policy/authority "
        "configuration is unavailable. Pyodide retains explicit governed declarations "
        "and denies their effects without policy.",
        file=sys.stderr,
    )
    return True


_BUILD_MAX_AST_NODES = 5_000
_BUILD_MAX_AST_ITEMS = 100_000


def _build_syntax_nodes(ast, *, target: str) -> tuple[object, ...]:
    try:
        return tuple(
            walk_ast(
                ast, max_nodes=_BUILD_MAX_AST_NODES, max_items=_BUILD_MAX_AST_ITEMS
            )
        )
    except SourceLimitError as error:
        raise ValueError(f"{target} AST analysis budget exceeded: {error}") from error


def _validate_build_mode(ast, syntax_nodes: tuple[object, ...] | None = None) -> None:
    """Preserve strict initialization before any backend artifact is emitted."""
    if not ast.header or ast.header.mode != "strict":
        return
    if syntax_nodes is None:
        syntax_nodes = _build_syntax_nodes(ast, target="Strict build")
    for node in syntax_nodes:
        if isinstance(node, VariableDecl) and node.init_expr is None:
            raise ValueError("Strict build requires every variable to be initialized")


def _uses_callable_annotations(syntax_nodes: Iterable[object]) -> bool:
    """Keep code generation stable for programs without callable annotations."""
    for node in syntax_nodes:
        annotations: tuple[str | None, ...]
        if isinstance(node, VariableDecl):
            annotations = (node.var_type,)
        elif isinstance(node, TypeAliasDecl):
            annotations = (node.target,)
        elif isinstance(node, StructDecl):
            annotations = tuple(annotation for _, annotation in node.fields)
        elif isinstance(
            node, (FunctionDecl, GovernedFunctionDecl, LambdaExpr, MorphDef)
        ):
            annotations = (
                getattr(node, "return_type", None),
                *(annotation for _, annotation in node.params),
            )
        else:
            annotations = ()
        if any(
            annotation and re.search(r"\bCallable\s*\[", annotation, re.IGNORECASE)
            for annotation in annotations
        ):
            return True
    return False


def _transpile_to_js(
    ast,
    *,
    policy: str | None = None,
    modules=(),
    context_schema: ContextSchema | None = None,
    header: str = "",
    debug_sites: list[DebugSite] | None = None,
) -> str:
    """Render the checked language subset for governed Node or the legacy standalone target."""
    from utf.thirsty_lang.binary_codec import MODULE as BINARY_MODULE
    from utf.thirsty_lang.casing_tools import MODULE as CASING_MODULE
    from utf.thirsty_lang.crypto_tools import MODULE as CRYPTO_MODULE
    from utf.thirsty_lang.csv_codec import MODULE as CSV_MODULE
    from utf.thirsty_lang.decimal_statistics import MODULE as STATISTICS_MODULE
    from utf.thirsty_lang.dns_tools import MODULE as DNS_MODULE
    from utf.thirsty_lang.grapheme_tools import MODULE as GRAPHEME_MODULE
    from utf.thirsty_lang.https_tools import MODULE as HTTPS_MODULE
    from utf.thirsty_lang.js_host import host_prelude
    from utf.thirsty_lang.js_input import (
        FILE_CHUNKS_MODULE,
        FILE_LINES_MODULE,
        READ_TARGETS,
    )
    from utf.thirsty_lang.js_path import PATH_MODULE
    from utf.thirsty_lang.js_stdin import STDIN_MARKER, STDIN_RUNTIME
    from utf.thirsty_lang.js_stdlib import NODE_BUILTINS
    from utf.thirsty_lang.js_times import times_runtime
    from utf.thirsty_lang.js_tscgb import TSCGB_MODULE
    from utf.thirsty_lang.range_value import RANGE_MODULE
    from utf.thirsty_lang.sqlite_snapshot import MODULE as SQLITE_MODULE
    from utf.thirsty_lang.time_tools import TIME_MODULE
    from utf.thirsty_lang.timezone_tools import MODULE as TIMEZONE_MODULE
    from utf.thirsty_lang.toml_codec import MODULE as TOML_MODULE
    from utf.thirsty_lang.typesys import (
        BytesType,
        PositionalTupleType,
        SetType,
        TaskType,
        TupleType,
        UnfoldType,
    )
    from utf.thirsty_lang.unfold_value import UNFOLD_MODULE
    from utf.thirsty_lang.url_tools import MODULE as URL_MODULE

    if getattr(ast, "parse_failed", False):
        raise ValueError("Cannot compile a malformed program")
    block = module_shield(ast)
    if block is not None:
        _validate_build_mode(ast)
        if policy is None:
            raise ValueError("a shield requires a policy-bound Node host")
        return header + _shield_javascript(
            checked_body(block), policy, context_schema=context_schema
        )
    guarded = policy is not None
    primitives = _JS_GOVERNED_PRIMITIVES if guarded else _JS_PRIMITIVES
    lines = ["// Generated by Thirsty-Lang compiler", primitives, ""]
    input_modules = {
        PATH_MODULE,
        TIME_MODULE,
        *(module for module, _ in READ_TARGETS.values()),
    }
    programs = tuple(module.program for module in modules) if modules else (ast,)
    if programs[0] is not ast:
        raise ValueError("Governed JavaScript requires the checked module instance")
    program_syntax = tuple(
        _build_syntax_nodes(program, target="JS") for program in programs
    )
    if not guarded and any(isinstance(stmt, TypeAliasDecl) for stmt in ast.stmts):
        raise ValueError("Type aliases require a policy-bound JavaScript host")
    interfaces = any(
        isinstance(stmt, InterfaceDecl)
        for program in programs
        for stmt in program.stmts
    )
    payload_enums = any(
        isinstance(stmt, EnumDecl) and stmt.payloads
        for program in programs
        for stmt in program.stmts
    )
    if interfaces and not guarded:
        raise ValueError("Interfaces require a policy-bound JavaScript host")
    callables = (
        interfaces
        or payload_enums
        or any(_uses_callable_annotations(nodes) for nodes in program_syntax)
    )
    if callables and not guarded:
        raise ValueError("Callable annotations require a policy-bound JavaScript host")
    imported_paths = {
        stmt.module_path
        for program in programs
        for stmt in program.stmts
        if isinstance(stmt, ImportStmt)
    }
    reads = bool(imported_paths & input_modules)
    stream_operators = UNFOLD_MODULE in imported_paths
    runtime_features: set[type] = set()
    call_fields: set[str] = set()
    closure_tags: dict[int, str] = {}
    nominal_initializations: list[tuple[int, str]] = []
    fountain_tests: set[int] = set()
    module_metadata = []
    for index, program in enumerate(programs):
        syntax_nodes = program_syntax[index]
        checked = None
        tags: dict[int, str] = {}
        if guarded:
            if modules:
                checked = modules[index].checked_ir
                if checked is None or checked.program is not program:
                    raise ValueError(
                        "Governed JavaScript requires the checked module instance"
                    )
            tags, tested_fountains = _js_nominal_metadata(
                program, index, checked, syntax_nodes
            )
            closure_tags.update(tags)
            fountain_tests.update(tested_fountains)
        module_metadata.append((checked, tags, syntax_nodes))
    if policy is not None:
        prelude_index = len(lines)
        lines.append("")
        lines.extend(
            f"const {_js_name(name)} = {intrinsic};"
            for name, intrinsic in NODE_BUILTINS.items()
        )
        for index, module in enumerate(modules[1:], 1):
            mode = module.program.header.mode if module.program.header else None
            lines.append(
                f"// Dependency {json.dumps(module.path)} SHA-256: {module.digest}"
            )
            lines.append(f"function __sourceModule{index}() {{")
            flags = f"{json.dumps(mode == 'pure')}, {json.dumps(mode == 'strict')}"
            lines.append(f"return __inMode({flags}, () => {{")
            runtime_features.update(
                _emit_js_module(
                    module.program,
                    lines,
                    True,
                    modules,
                    module.imports,
                    index,
                    call_fields,
                    closure_tags,
                    nominal_initializations,
                    fountain_tests,
                    *module_metadata[index],
                    callables=callables,
                    payload_enums=payload_enums,
                )
            )
            _emit_js_exports(module.program, lines)
            lines.append("});")
            lines.append("}")
        lines.append("function __executeGuest() {")
    runtime_features.update(
        _emit_js_module(
            ast,
            lines,
            guarded,
            modules,
            modules[0].imports if modules else {},
            0,
            call_fields,
            closure_tags,
            nominal_initializations,
            fountain_tests,
            *module_metadata[0],
            callables=callables,
            payload_enums=payload_enums,
        )
    )
    if TypeTest in runtime_features:
        for line, tag in reversed(nominal_initializations):
            lines.insert(line, f"__typeTestNominals.add({json.dumps(tag)});")
    if policy is not None:
        mode = ast.header.mode if ast.header else None
        streaming_https = https_stream.MODULE in imported_paths
        generators = stream_operators or streaming_https or GeneratorDecl in runtime_features
        lines[prelude_index] = host_prelude(
            policy,
            pure=mode == "pure",
            strict=mode == "strict",
            csv=CSV_MODULE in imported_paths,
            toml=TOML_MODULE in imported_paths,
            yaml="thirst::yaml" in imported_paths,
            logging="thirst::log" in imported_paths,
            testing="thirst::test" in imported_paths,
            graphemes=GRAPHEME_MODULE in imported_paths,
            casing=CASING_MODULE in imported_paths,
            timezones=TIMEZONE_MODULE in imported_paths,
            urls=URL_MODULE in imported_paths,
            dns=DNS_MODULE in imported_paths,
            async_dns=async_dns.MODULE in imported_paths,
            async_https=async_https.MODULE in imported_paths,
            https=HTTPS_MODULE in imported_paths,
            https_stream=streaming_https,
            statistics=STATISTICS_MODULE in imported_paths,
            callables=callables,
            interfaces=interfaces,
            crypto=CRYPTO_MODULE in imported_paths,
            set_contracts=SetType in runtime_features,
            tuple_contracts=TupleType in runtime_features,
            positional_tuple_contracts=PositionalTupleType in runtime_features,
            bytes_contracts=BytesType in runtime_features,
            task_contracts=TaskType in runtime_features,
            task_operations=task_operations.MODULE in imported_paths,
            file_chunks=FILE_CHUNKS_MODULE in imported_paths,
            file_lines=FILE_LINES_MODULE in imported_paths,
            sqlite_snapshot=SQLITE_MODULE in imported_paths,
            ranges=RANGE_MODULE in imported_paths,
            reservoirs=RESERVOIR_MODULE in imported_paths,
            tscgb=TSCGB_MODULE in imported_paths,
            binary=BINARY_MODULE in imported_paths,
            enum_matches=MatchStmt in runtime_features,
            type_tests=TypeTest in runtime_features,
            fountain_type_tests=bool(fountain_tests),
            payload_enums=payload_enums or EnumValue in runtime_features,
            unfolds=bool({UNFOLD_MODULE, FILE_LINES_MODULE} & imported_paths)
            or generators,
            typed_unfolds=UnfoldType in runtime_features,
            stream_operators=stream_operators,
            generators=generators,
            fountains=ClassDecl in runtime_features,
            fountain_iterables=IterableFountainDecl in runtime_features,
            combines=CombineExpr in runtime_features,
            collection_flows=bool(
                {FloodExpr, DripExpr, EvaporateExpr} & runtime_features
            ),
            local_sources=len(modules) > 1,
            context_schema=context_schema,
            governed_calls=(
                frozenset(call_fields)
                if GovernedFunctionDecl in runtime_features
                else None
            ),
        )
        if {
            ReservoirComprehension,
            SetComprehension,
            DictComprehension,
        } & runtime_features:
            lines[prelude_index] += _JS_COMPREHENSION_LIMITS
        lines.append("}")
        if SipStmt in runtime_features:
            lines.insert(1, STDIN_MARKER)
            lines.append(STDIN_RUNTIME)
            reads = True
        lines.extend(["try {", "  __broker('bind');", "  __executeGuest();"])
        if generators:
            lines.append("  if (__terminalError) throw __terminalError;")
        lines.append("} catch (error) {")
        if generators:
            lines.append("  error = __terminalError ?? error;")
        lines.extend(
            [
                (
                    "  console.error(error.executionStop ? error.message : "
                    "error.status === 2 ? 'Governance denied' : 'Governed Node execution failed');"
                    if reads
                    else "  console.error(error.message);"
                ),
                JS_LOCATION_REPORT,
                "  process.exitCode = error.status === 2 ? 2 : 1;",
                "}",
            ]
        )
    elif any(
        isinstance(stmt, VariableDecl) and stmt.name == "main" and stmt.init_expr
        for stmt in ast.stmts
    ):
        lines.append(f"console.log(__display({_js_name('main')}));")
    if TimesStmt in runtime_features:
        lines.append(times_runtime())
    code = header + "\n".join(lines)
    if guarded:
        return emit_js_locations(
            code,
            tuple(module.path for module in modules) or ("<source>",),
            debug_sites=debug_sites,
        )
    return code


def _js_nominal_metadata(
    ast, index: int, checked, syntax_nodes: tuple[object, ...]
) -> tuple[dict[int, str], set[int]]:
    from utf.thirsty_lang.typesys import FountainType

    prefix = f"{index}:" if index else ""
    tags = {
        id(stmt): f"{stmt.name}@{prefix}{stmt.span[0]}:{stmt.span[1]}"
        for stmt in ast.stmts
        if isinstance(stmt, (EnumDecl, StructDecl, InterfaceDecl))
    }
    # Local fountains can be used in nested signatures and field annotations.
    # Their contracts use the same module/declaration tag as their factories.
    tested_fountains: set[int] = set()
    for node in syntax_nodes:
        if isinstance(node, ClassDecl):
            tags[id(node)] = _js_fountain_tag(node, index)
        if checked is not None and isinstance(node, TypeTest):
            # This walk also sees recovery handlers that lowering may omit.
            # Actual predicate emission still requires a checked instruction.
            instruction = checked.expression_instructions.get(id(node))
            if isinstance(instruction, TypeTestInstruction) and isinstance(
                instruction.target_type, FountainType
            ):
                tested_fountains.add(id(instruction.target_type.declaration_id))
    return tags, tested_fountains


def _js_fountain_tag(stmt: ClassDecl, index: int) -> str:
    return f"fountain:{stmt.name}@{index}:{stmt.span[0]}:{stmt.span[1]}"


def _js_fountain_readiness(stmt: ClassDecl) -> str:
    return f"__fountainReady_{stmt.span[0]}_{stmt.span[1]}"


def _emit_js_module(
    ast,
    lines,
    guarded,
    modules,
    local_imports,
    index,
    call_fields,
    closure_tags,
    nominal_initializations,
    fountain_tests,
    checked,
    nominal_tags,
    syntax_nodes: tuple[object, ...],
    *,
    callables=False,
    payload_enums=False,
):
    """Emit declarations and effects into the entry or a fresh module scope."""
    from utf.thirsty_lang.effect_bounds import checked_effects
    from utf.thirsty_lang.effect_instructions import ImportModule
    from utf.thirsty_lang.generator_support import generator_paths
    from utf.thirsty_lang.js_host import collection_contract
    from utf.thirsty_lang.js_stdlib import NODE_MODULES

    _validate_build_mode(ast, syntax_nodes)
    pure = bool(ast.header and ast.header.mode == "pure")

    from utf.thirsty_lang.ast import ModuleHeader, Program
    from utf.thirsty_lang.typesys import (
        BytesType,
        FountainType,
        PositionalTupleType,
        SetType,
        TaskType,
        TupleType,
        Type,
        UnfoldType,
    )

    modeled_nodes = {
        Program,
        ModuleHeader,
        IntLiteral,
        FloatLiteral,
        StringLiteral,
        BoolLiteral,
        NoneLiteral,
        Identifier,
        ArrayLiteral,
        BinaryOp,
        UnaryOp,
        CallExpr,
        ExprStmt,
        ReturnStmt,
        VariableDecl,
        AssignStmt,
        FunctionDecl,
        BlockStmt,
    }
    if guarded:
        modeled_nodes.update(
            {
                CStyleForStmt,
                CascadeCall,
                ClassDecl,
                CleanupStmt,
                CombineExpr,
                CondenseExpr,
                ComprehensionClause,
                DictComprehension,
                DictLiteral,
                DripExpr,
                EnumDecl,
                EvaporateExpr,
                FloodExpr,
                TypeAliasDecl,
                ForStmt,
                GeneratorDecl,
                GeneratorExpr,
                GovernedFunctionDecl,
                GuardExpr,
                TypeTest,
                IfStmt,
                ImportStmt,
                InterfaceDecl,
                IterableFountainDecl,
                LambdaExpr,
                LoopControlStmt,
                MatchStmt,
                MemberAccess,
                MorphDef,
                NewExpr,
                PipeExpr,
                PipelineExpr,
                PourStmt,
                QuenchedLiteral,
                ReservoirComprehension,
                SetComprehension,
                ResultLiteral,
                SipStmt,
                SliceExpr,
                SpillageStmt,
                StructDecl,
                Subscript,
                SymbolStmt,
                ThrowStmt,
                TimesStmt,
                WhileStmt,
                YieldStmt,
            }
        )
    functions = {s.name for s in ast.stmts if type(s) is FunctionDecl}
    imports = {id(s) for s in ast.stmts if type(s) is ImportStmt}
    type_aliases = {id(stmt) for stmt in ast.stmts if isinstance(stmt, TypeAliasDecl)}

    runtime_features: set[type] = set()
    method_receivers: dict[int, str] = {}

    for node in syntax_nodes:
        if isinstance(
            node,
            (
                CombineExpr,
                DripExpr,
                EvaporateExpr,
                FloodExpr,
                MatchStmt,
                ReservoirComprehension,
                DictComprehension,
                SetComprehension,
                SipStmt,
                TimesStmt,
                TypeTest,
            ),
        ):
            runtime_features.add(type(node))
        if isinstance(node, MatchStmt) and node.bindings:
            runtime_features.add(EnumValue)
        if isinstance(node, (GeneratorDecl, GeneratorExpr)):
            if not guarded:
                raise ValueError("A generator requires a policy-bound JavaScript host")
            generator_paths(node.body)
            runtime_features.add(GeneratorDecl)
        if isinstance(node, SipStmt) and not isinstance(node.target, Identifier):
            raise ValueError("Governed Node sip requires a named mutable target")
        if type(node) not in modeled_nodes:
            raise ValueError(f"JS target does not support {type(node).__name__}")
        if isinstance(node, ClassDecl):
            runtime_features.add(ClassDecl)
            if isinstance(node, IterableFountainDecl):
                from utf.thirsty_lang.iteration_protocol import require_iterator_method

                require_iterator_method(node)
                runtime_features.update((IterableFountainDecl, GeneratorDecl))
            field_names = [field[0] for field in node.fields]
            method_names = [method.name for method in node.methods]
            if len(set(field_names + method_names)) != len(field_names) + len(
                method_names
            ):
                raise ValueError("Governed Node requires unambiguous fountain members")
            for method in node.methods:
                receiver = _js_receiver_parameter(method.params) or "this"
                method_receivers[id(method)] = receiver
                if method.name == "init":
                    if isinstance(method, GeneratorDecl):
                        raise ValueError("A fountain initializer cannot be a generator")
                    validate_defaults(
                        method.defaults,
                        len(method.params),
                        unavailable=("this", receiver),
                    )
        if isinstance(node, GovernedFunctionDecl):
            runtime_features.add(GovernedFunctionDecl)
            call_fields.update(name for name, _ in node.params if name != "result")
            if id(node) in method_receivers:
                call_fields.add(method_receivers[id(node)])
        if isinstance(node, ImportStmt) and (
            id(node) not in imports
            or (node.module_path not in NODE_MODULES and id(node) not in local_imports)
        ):
            raise ValueError(
                f"Governed JS does not support import {node.module_path!r} at this location"
            )
        if isinstance(node, (EnumDecl, StructDecl)) and id(node) not in nominal_tags:
            raise ValueError(
                "Governed JS requires module-scope enum and struct declarations"
            )
        if isinstance(node, InterfaceDecl) and id(node) not in nominal_tags:
            raise ValueError("Governed JS requires module-scope interface declarations")
        if isinstance(node, TypeAliasDecl) and id(node) not in type_aliases:
            raise ValueError(
                "Governed JS requires module-scope type alias declarations"
            )
        if (
            isinstance(node, (FunctionDecl, GovernedFunctionDecl, LambdaExpr, MorphDef))
            and node.defaults
        ):
            if not guarded:
                raise ValueError(
                    "Standalone JavaScript does not support parameter defaults"
                )
            validate_defaults(node.defaults, len(node.params))
        if (
            isinstance(node, (FunctionDecl, GovernedFunctionDecl, GeneratorExpr))
            and node.effects is not None
        ):
            if not guarded:
                raise ValueError(
                    "An effects clause requires a policy-bound JavaScript host"
                )
            checked_effects(node.effects)
        if not guarded and isinstance(node, (CallExpr, NewExpr)) and node.arg_names:
            raise ValueError("Standalone JavaScript does not support named arguments")
        if not guarded and isinstance(node, CallExpr):
            callee = node.callee
            if not isinstance(callee, Identifier) or callee.name not in functions:
                raise ValueError("JS target only supports calls to modeled functions")

    def validate_scope(statements, names=()):
        seen = set(names)
        for stmt in statements:
            if isinstance(
                stmt,
                (
                    VariableDecl,
                    SymbolStmt,
                    FunctionDecl,
                    GovernedFunctionDecl,
                    ClassDecl,
                    ImportStmt,
                    EnumDecl,
                    InterfaceDecl,
                    MorphDef,
                    StructDecl,
                ),
            ):
                if isinstance(stmt, ImportStmt):
                    name = stmt.alias or stmt.module_path
                elif isinstance(stmt, SymbolStmt):
                    name = stmt.symbol_name
                else:
                    name = stmt.name
                if name in seen:
                    raise ValueError("JS target rejects duplicate bindings in a scope")
                seen.add(name)
            if type(stmt) in (FunctionDecl, GovernedFunctionDecl, MorphDef):
                body = (
                    stmt.body.statements
                    if isinstance(stmt.body, BlockStmt)
                    else [stmt.body]
                )
                validate_scope(body, () if guarded else (p[0] for p in stmt.params))

    validate_scope(ast.stmts)
    if guarded and checked is None:
        # Direct AST callers get backend validation before diagnostics from
        # the checker. Source-closure callers already provide checked modules.
        from utf.thirsty_lang.checked_ir import check_module_ir

        checked = check_module_ir(ast)
        _, tested_fountains = _js_nominal_metadata(ast, index, checked, syntax_nodes)
        fountain_tests.update(tested_fountains)

    def contract_for(
        stmt,
        annotation,
        *,
        field=False,
        use_callable_metadata=False,
        use_effect_bound=False,
        instruction_type=None,
        use_payload_enums=False,
        use_module_index=False,
        use_fountain_readiness=False,
    ):
        if use_fountain_readiness:
            return _js_fountain_readiness(stmt) if id(stmt) in fountain_tests else None
        if use_module_index:
            return index
        if use_callable_metadata:
            return callables
        if use_payload_enums:
            return payload_enums
        if use_effect_bound:
            assert checked is not None
            return checked.declared_effects(stmt)
        if instruction_type is not None:
            assert checked is not None
            if isinstance(stmt, Expr):
                if issubclass(instruction_type, get_args(ExpressionInstruction)):
                    return checked.expression_instruction(stmt, instruction_type)
                return checked.invocation_instruction(stmt, instruction_type)
            if issubclass(instruction_type, get_args(ControlFlowInstruction)):
                return checked.control_flow_instruction(stmt, instruction_type)
            if issubclass(instruction_type, get_args(WriteInstruction)):
                return checked.write_instruction(stmt, instruction_type)
            return checked.effect_instruction(stmt, instruction_type)
        descriptor: Type | None
        if isinstance(stmt, TypeTestInstruction):
            annotation = stmt.annotation
            descriptor = stmt.target_type
            field = True
        elif isinstance(stmt, DeclareVariable):
            annotation = stmt.annotation
            descriptor = stmt.binding_type if annotation is not None else None
            # An explicit scalar or nominal type applies from the first write.
            field = annotation is not None
        else:
            descriptor = (
                checked.resolve_annotation(stmt, annotation)
                if checked is not None and annotation is not None
                else None
            )
        contract = collection_contract(
            annotation,
            checked_type=descriptor,
            nominal_tags=closure_tags or nominal_tags,
            field=field,
        )
        pending = [contract]
        while pending:
            part = pending.pop()
            if part == "Bytes":
                runtime_features.add(BytesType)
            elif isinstance(part, tuple):
                if part[0] == "Unfold":
                    runtime_features.add(UnfoldType)
                if part[0] == "Set":
                    runtime_features.add(SetType)
                elif part[0] == "Tuple":
                    runtime_features.add(TupleType)
                elif part[0] == "TupleShape":
                    runtime_features.add(PositionalTupleType)
                elif part[0] == "Task":
                    runtime_features.add(TaskType)
                pending.extend(part[1:])
        if isinstance(stmt, TypeTestInstruction):
            readiness = None
            if isinstance(descriptor, FountainType):
                declaration = descriptor.declaration_id
                assert isinstance(declaration, ClassDecl)
                if id(declaration) in nominal_tags:
                    readiness = _js_fountain_readiness(declaration)
            return contract, readiness
        return contract

    def bindings(statements):
        contracts = {}
        for stmt in statements:
            if isinstance(stmt, VariableDecl):
                declaration = contract_for(stmt, None, instruction_type=DeclareVariable)
                contracts[declaration.name] = contract_for(declaration, None)
        return contracts

    globals_ = bindings(ast.stmts) if guarded else None
    module_start = len(lines)
    # Generate main execution
    for stmt in ast.stmts:
        statement_start = len(lines)
        if isinstance(stmt, TypeAliasDecl):
            lines.append(f"__step('{stmt.span[0]}:{stmt.span[1]}');")
        elif isinstance(stmt, (EnumDecl, StructDecl, InterfaceDecl)):
            loc = f"{stmt.span[0]}:{stmt.span[1]}"
            entries: list
            if isinstance(stmt, EnumDecl):
                if stmt.payloads:
                    definition = "__definePayloadEnum"
                    entries = [
                        (
                            variant,
                            [
                                (name, contract_for(stmt, annotation, field=True))
                                for name, annotation in stmt.payloads.get(variant, ())
                            ],
                        )
                        for variant in stmt.variants
                    ]
                else:
                    definition = "__defineEnum"
                    entries = stmt.variants
            elif isinstance(stmt, InterfaceDecl):
                definition = "__defineInterface"
                entries = [
                    (
                        name,
                        tuple(parameter for parameter, _ in params),
                        (
                            "Callable",
                            contract_for(stmt, result, field=True),
                            *(
                                contract_for(stmt, annotation, field=True)
                                for _, annotation in params
                            ),
                        ),
                    )
                    for name, params, result in stmt.methods
                ]
            else:
                definition = "__defineStruct"
                entries = [
                    (name, contract_for(stmt, annotation, field=True))
                    for name, annotation in stmt.fields
                ]
            lines.append(f"__step('{loc}');")
            args = ", ".join(
                json.dumps(item)
                for item in (stmt.name, nominal_tags[id(stmt)], entries, loc)
            )
            lines.append(f"const {_js_name(stmt.name)} = {definition}({args});")
            nominal_initializations.append((len(lines), nominal_tags[id(stmt)]))
        elif isinstance(stmt, ImportStmt) and id(stmt) in local_imports:
            dependency_index = local_imports[id(stmt)]
            path = json.dumps(modules[dependency_index].path)
            integrity = json.dumps(modules[dependency_index].source_integrity)
            instruction = contract_for(stmt, None, instruction_type=ImportModule)
            binding = _js_name(instruction.binding)
            lines.append(f"__step('{stmt.span[0]}:{stmt.span[1]}');")
            lines.append(
                f"const {binding} = __importSource({path}, {integrity}, __sourceModule{dependency_index});"
            )
        else:
            _js_stmt(
                stmt,
                lines,
                indent=0,
                contracts=globals_,
                contract_for=contract_for,
                pure=pure,
            )
            lines.append("")
            continue
        if guarded:
            mark_js_lines(lines, statement_start, span=stmt.span, statement=True)
    if guarded:
        mark_js_lines(lines, module_start, module=index)
    return runtime_features


def _emit_js_exports(ast, lines):
    from utf.thirsty_lang.module_system import BUILTINS

    names = []
    for stmt in ast.stmts:
        if isinstance(stmt, ImportStmt):
            name = stmt.alias or stmt.module_path
        elif isinstance(stmt, SymbolStmt):
            name = stmt.symbol_name
        elif isinstance(
            stmt,
            (
                VariableDecl,
                FunctionDecl,
                GovernedFunctionDecl,
                ClassDecl,
                MorphDef,
                EnumDecl,
                InterfaceDecl,
                StructDecl,
            ),
        ):
            name = stmt.name
        else:
            continue
        if name not in BUILTINS and name not in {"print", "pour"}:
            names.append(name)
    entries = ", ".join(f"[{json.dumps(name)}, {_js_name(name)}]" for name in names)
    lines.append(f"return __sourceNamespace([{entries}]);")


_JS_PRIMITIVES_TEMPLATE = """'use strict';
const __repeatSequenceLimit = /*__SEQUENCE_RESULT_LIMIT__*/;
const __repeatIndexMax = /*__REPEAT_INDEX_MAX__*/;
const __immutableSequences = new WeakMap();
const __nominalValues = new WeakMap();
const __resultValues = new WeakMap();
function __display(v, active = new Set(), quoted = false) {
  if (v === null) return 'None';
  if (v instanceof Error) return v.message;
  if (v === true) return 'True';
  if (v === false) return 'False';
  if (Object.is(v, -0)) return '-0.0';
  if (typeof v === 'number' && Number.isInteger(v)) return String(v) + '.0';
  const decimal = __decimalValues.get(v);
  if (decimal) return __renderDecimal(decimal.coefficient, decimal.scale);
  const result = __resultValues.get(v);
  if (result) {
    const variant = result.ok ? 'ok' : 'err';
    if (active.has(v)) return '...';
    active.add(v);
    const payload = typeof result.payload === 'string' ? __quotedSequence(result.payload) : __display(result.payload, active, true);
    active.delete(v);
    return 'result ' + variant + '(' + payload + ')';
  }
  const nominal = __nominalValues.get(v);
  if (nominal) return __displayNominal(v, nominal, active);
  const immutable = __immutableSequences.get(v);
  if (immutable) return __displayImmutable(v, immutable, active);
  const list = Array.isArray(v);
  if (v instanceof Set) return 'set(' + __display(Array.from(v), active, quoted) + ')';
  if (list || v instanceof Map) {
    if (active.has(v)) return list ? '[...]' : '{...}';
    active.add(v);
    const render = x => typeof x === 'string' ? (quoted ? __quotedSequence(x) : JSON.stringify(x))
      : __display(x, active, quoted);
    const result = list ? '[' + v.map(render).join(', ') + ']'
      : '{' + Array.from(v, ([key, value]) => render(key) + ': ' + render(value)).join(', ') + '}';
    active.delete(v);
    return result;
  }
  return String(v);
}
function __equal(a, b) {
  if (a === b) return true;
  const da = __decimalValues.get(a), db = __decimalValues.get(b);
  if (da || db) return Boolean(da && db && da.coefficient === db.coefficient && da.scale === db.scale);
  const resultA = __resultValues.get(a), resultB = __resultValues.get(b);
  if (resultA || resultB) return Boolean(resultA && resultB && resultA.ok === resultB.ok &&
    __equal(resultA.payload, resultB.payload));
  const nominalA = __nominalValues.get(a), nominalB = __nominalValues.get(b);
  if (nominalA || nominalB) return __equalNominal(nominalA, nominalB);
  const left = __immutableSequences.get(a), right = __immutableSequences.get(b);
  if (left || right) return __equalImmutable(left, right);
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => __equal(v, b[i]));
  if (a instanceof Map) {
    if (!(b instanceof Map) || a.size !== b.size) return false;
    if (a === b) return true;
    for (const [key, value] of a) {
      if (!b.has(key) || !__equal(value, b.get(key))) return false;
    }
    return true;
  }
  if (a instanceof Set) {
    if (!(b instanceof Set) || a.size !== b.size) return false;
    /*__SET_EQUALITY__*/
  }
  const numeric = x => ['number', 'bigint', 'boolean'].includes(typeof x);
  return numeric(a) && numeric(b) ? a == b : a === b;
}
function __intDivide(a, b) {
  if (b === 0n) throw new Error('Division by zero');
  const negative = (a < 0n) !== (b < 0n);
  a = a < 0n ? -a : a; b = b < 0n ? -b : b;
  if (a === 0n) return negative ? -0 : 0;
  let exponent = a.toString(2).length - b.toString(2).length;
  if (exponent >= 0 ? a < (b << BigInt(exponent)) : (a << BigInt(-exponent)) < b) exponent--;
  if (exponent > 1023) throw new Error('Integer division overflow');
  if (exponent < -1075) return negative ? -0 : 0;
  const shift = exponent < -1022 ? 1074 : 52 - exponent;
  const numerator = shift >= 0 ? a << BigInt(shift) : a;
  const denominator = shift >= 0 ? b : b << BigInt(-shift);
  let quotient = numerator / denominator;
  const remainder = numerator % denominator;
  if (2n * remainder > denominator || (2n * remainder === denominator && quotient % 2n === 1n)) quotient++;
  const result = Number(quotient) * (2 ** (-shift));
  if (!Number.isFinite(result)) throw new Error('Integer division overflow');
  return negative ? -result : result;
}
function __truth(v) {
  const decimal = __decimalValues.get(v);
  if (decimal) return decimal.coefficient !== 0n;
  if (typeof v === 'number') return v !== 0;
  if (v instanceof Map || v instanceof Set) return v.size !== 0;
  const immutable = __immutableSequences.get(v);
  if (immutable) return immutable.items.length !== 0;
  return Array.isArray(v) || typeof v === 'string' ? v.length !== 0 : Boolean(v);
}
/*__INTEGER_LIMIT_HELPERS__*/function __neg(v) {
  const decimal = __decimalValues.get(v);
  if (decimal) return __makeDecimal(-decimal.coefficient, decimal.scale);
  if (typeof v === 'boolean') throw new TypeError('Unary minus does not accept Bool');
  if (!['number', 'bigint'].includes(typeof v)) throw new Error('Numeric operand required');
/*__INTEGER_LIMIT_NEGATION__*/  return -v;
}
/*__CONCAT_HELPER__*/function __binary(op, a, b) {
/*__TEXT_COMPARE__*/  const boolA = typeof a === 'boolean', boolB = typeof b === 'boolean';
  if (op === '==' || op === '!=') {
    if (a === null || b === null) return op === '==' ? a === b : a !== b;
    if (boolA !== boolB) throw new TypeError('Scalar equality cannot mix Bool with another type');
    return op === '==' ? __equal(a, b) : !__equal(a, b);
  }
  if (boolA || boolB) throw new TypeError('Arithmetic and ordering do not accept Bool');
  if (__decimalValues.has(a) || __decimalValues.has(b)) return __decimalBinary(op, a, b);
  const left = __immutableSequences.get(a), right = __immutableSequences.get(b);
  if (left || right) return __immutableBinary(op, a, b, left, right);
  if (op === '+' && typeof a === 'string' && typeof b === 'string') /*__CONCAT_BEFORE__*/return a + b;/*__CONCAT_AFTER__*/
  if (op === '+' && Array.isArray(a) && Array.isArray(b)) /*__CONCAT_BEFORE__*/return a.concat(b);/*__CONCAT_AFTER__*/
  if (op === '*' && (typeof a === 'string' || Array.isArray(a))) {
    if (typeof b !== 'bigint') throw new Error('Sequence repeat count must be Int');
    if (b < -__repeatIndexMax - 1n || b > __repeatIndexMax) {
      throw new RangeError('Sequence repeat count exceeds the index-sized Int range');
    }
    if (b <= 0n || a.length === 0) return typeof a === 'string' ? '' : [];
    if (b > BigInt(__repeatSequenceLimit) / BigInt(a.length)) {
      throw new RangeError('Sequence repeat resource limit exceeded');
    }
    const count = Number(b);
    /*__RESERVE_REPEAT__*/if (typeof a === 'string') return a.repeat(count);
    return Array.from({length: count * a.length}, (_, index) => a[index % a.length]);
  }
  if (op === '*' && (typeof b === 'string' || Array.isArray(b))) return __binary(op, b, a);
/*__SHIELD_TEXT_ORDER__*/  if (['<','<=','>','>='].includes(op) && Array.isArray(a) && Array.isArray(b)) {
    let i = 0;
    while (i < a.length && i < b.length && __equal(a[i], b[i])) i++;
    if (i < a.length && i < b.length) {
      // Native container comparison retains its existing element semantics.
      const aa = typeof a[i] === 'boolean' ? BigInt(a[i]) : a[i];
      const bb = typeof b[i] === 'boolean' ? BigInt(b[i]) : b[i];
      return __binary(op, aa, bb);
    }
    return __binary(op, BigInt(a.length), BigInt(b.length));
  }
  if (Array.isArray(a) || Array.isArray(b)) throw new Error('Array operators unsupported by JS target');
  const numeric = x => ['number', 'bigint'].includes(typeof x);
  if (!numeric(a) || !numeric(b)) throw new Error('Numeric operands required by JS target');
/*__INTEGER_LIMIT_OPERANDS__*/  if (op === '/' && typeof a === 'bigint' && typeof b === 'bigint') return __intDivide(a, b);
  if (op === '<') return a < b;
  if (op === '<=') return a <= b;
  if (op === '>') return a > b;
  if (op === '>=') return a >= b;
  if (typeof a !== typeof b || op === '/') {
    if ((typeof a === 'bigint' && !Number.isFinite(Number(a))) ||
        (typeof b === 'bigint' && !Number.isFinite(Number(b)))) throw new Error('Integer conversion overflow');
    a = Number(a); b = Number(b);
  }
  if ((op === '/' || op === '%') && (b === 0 || b === 0n)) throw new Error('Division by zero');
/*__INTEGER_ARITHMETIC_RESULTS__*/  if (op === '/') return a / b;
  if (op === '%') {
    let r = a % b;
    if (r === 0) return b < 0 ? -0 : 0;
    return r !== 0n && ((r < 0) !== (b < 0)) ? r + b : r;
  }
  throw new Error('Unsupported operator');
}
""".replace("/*__REPEAT_INDEX_MAX__*/", f"{sys.maxsize}n")

_JS_INTEGER_LIMIT_HELPERS = r"""const __integerBitLimit = Number(
  process.env./*__INTEGER_BITS_ENV__*/ ?? /*__DEFAULT_MAX_INTEGER_BITS__*/
);
if (!Number.isSafeInteger(__integerBitLimit) ||
    __integerBitLimit < 0 || __integerBitLimit > /*__MAX_INTEGER_BITS__*/) {
  throw new RangeError('Invalid Node integer bit limit');
}
const __integerMagnitude = 1n << BigInt(__integerBitLimit);
const __integerProductSmall = 1n << BigInt(Math.floor(__integerBitLimit / 2));
function __checkIntegerWidth(value) {
  if (typeof value === 'bigint' && (value <= -__integerMagnitude || value >= __integerMagnitude)) {
    __stop(/*__INTEGER_LIMIT_ERROR__*/);
  }
  return value;
}
function __integerWidth(value) {
  return value.toString(2).length - (value < 0n ? 1 : 0);
}
function __checkIntegerProduct(a, b) {
  if (typeof a === 'bigint' && a !== 0n && b !== 0n &&
      (a <= -__integerProductSmall || a >= __integerProductSmall ||
       b <= -__integerProductSmall || b >= __integerProductSmall) &&
      __integerWidth(a) + __integerWidth(b) - 1 > __integerBitLimit) {
    __stop(/*__INTEGER_LIMIT_ERROR__*/);
  }
}
"""
_JS_INTEGER_LIMIT_OPERANDS = """  if (op === '+' || op === '-' || op === '*' || op === '/' || op === '%') {
    __checkIntegerWidth(a);
    __checkIntegerWidth(b);
  }
"""
_JS_BOUNDED_ARITHMETIC_RESULTS = """  if (op === '+') return __checkIntegerWidth(a + b);
  if (op === '-') return __checkIntegerWidth(a - b);
  if (op === '*') {
    __checkIntegerProduct(a, b);
    return __checkIntegerWidth(a * b);
  }
"""
_JS_PLAIN_ARITHMETIC_RESULTS = """  if (op === '+') return a + b;
  if (op === '-') return a - b;
  if (op === '*') return a * b;
"""


def _plain_integer_arithmetic(primitives: str) -> str:
    return (
        primitives.replace("/*__INTEGER_LIMIT_HELPERS__*/", "")
        .replace("/*__INTEGER_LIMIT_NEGATION__*/", "")
        .replace("/*__INTEGER_LIMIT_OPERANDS__*/", "")
        .replace("/*__INTEGER_ARITHMETIC_RESULTS__*/", _JS_PLAIN_ARITHMETIC_RESULTS)
    )


# One counter for the entire module closure, even when only an import
# contains a comprehension. A dictionary key/value pair is one selection.
_JS_COMPREHENSION_LIMITS = f"""
const __entryLimit = Number(process.env.THIRSTY_JS_MAX_COMPREHENSION_ENTRIES ?? __repeatSequenceLimit);
let __projectionsLeft = BigInt(process.env.THIRSTY_JS_MAX_TOTAL_COMPREHENSION_ENTRIES ?? {MAX_SEQUENCE_RESULT_UNITS}n);
if (!Number.isSafeInteger(__entryLimit) || __entryLimit < 0 || __entryLimit > __repeatSequenceLimit ||
    __projectionsLeft < 0n || __projectionsLeft > 9223372036854775807n) {{
  throw new RangeError('Invalid comprehension entry limit');
}}
function __reserveProjection(count, loc) {{
  if (count >= __entryLimit) throw new RangeError('Comprehension result limit exceeded');
  if (__projectionsLeft === 0n) __stop('{TOTAL_COMPREHENSION_LIMIT_ERROR}', loc);
  __projectionsLeft--;
}}
"""


# A native JS Set normalizes -0 to +0. Keep the first representative in
# the value column of the same ordered index used for membership.
_JS_ORDERED_SET = """
class __GuestSet {
  #keyOf;
  #members;
  constructor(keyOf, members) {
    this.#keyOf = keyOf;
    this.#members = members;
  }
  get size() { return this.#members.size; }
  has(value) { return this.#members.has(this.#keyOf(value, false)); }
  [Symbol.iterator]() { return this.#members.values(); }
}
"""

_JS_TEXT_COMPARISON = """  if (['==','!=','<','<=','>','>='].includes(op)) {
    if (typeof a === 'string' && typeof b === 'string') return __binary(op, __textOrder(a, b), 0);
/*__CHECK_SEQUENCE_PAIR__*/  }
"""

_JS_TEXT_ORDER = """function __textOrder(a, b) {
  let i = 0, compared = 0;
  while (i < a.length && i < b.length) {
/*__TEXT_PAIR_STEP__*/    const x = a.codePointAt(i), y = b.codePointAt(i);
    if (x !== y) return x < y ? -1 : 1;
    i += x > 0xffff ? 2 : 1;
  }
  return i < a.length ? 1 : i < b.length ? -1 : 0;
}
"""

_JS_CHECK_SEQUENCE_PAIR = """    if (__matchingSequences(a, b)) {
      const decision = __sequencePair(op, a, b, 0);
      return decision === null ? __binary(op, 0, 0) : decision;
    }
"""

_JS_SEQUENCE_COMPARISON = """
function __matchingSequences(a, b) {
  if (Array.isArray(a)) return Array.isArray(b);
  const left = __immutableSequences.get(a);
  return Boolean(left && left.kind === __immutableSequences.get(b)?.kind);
}
// A null decision means equal. Continue with the enclosing pair's next slot.
function __sequencePair(op, a, b, depth) {
  if (a === b) return null;
  if (depth >= /*__PAIR_DEPTH__*/) throw new RangeError('Sequence comparison nesting limit exceeded');
  const left = __immutableSequences.get(a)?.items ?? a;
  const right = __immutableSequences.get(b)?.items ?? b;
  const equality = op === '==' || op === '!=';
  if (equality && left.length !== right.length) return op === '!=';
  const length = Math.min(left.length, right.length);
  for (let i = 0; i < length; i++) {
    __step('sequence comparison');
    const x = left[i], y = right[i];
    if (typeof x === 'string' && typeof y === 'string') {
      const order = __textOrder(x, y);
      if (order) return __binary(op, order, 0);
    } else if (__matchingSequences(x, y)) {
      const decision = __sequencePair(op, x, y, depth + 1);
      if (decision !== null) return decision;
    } else if (!__equal(x, y)) {
      if (equality) return op === '!=';
      return __binary(op, typeof x === 'boolean' ? BigInt(x) : x, typeof y === 'boolean' ? BigInt(y) : y);
    }
  }
  return left.length === right.length ? null : __binary(op, left.length, right.length);
}
""".replace("/*__PAIR_DEPTH__*/", str(MAX_COMPARISON_DEPTH))

_JS_PRIMITIVES_WITH_CONCAT = (
    (_JS_PRIMITIVES_TEMPLATE + DECIMAL_RUNTIME).replace(
        "/*__SEQUENCE_RESULT_LIMIT__*/", str(MAX_SEQUENCE_RESULT_UNITS)
    )
    .replace(
        "/*__CONCAT_HELPER__*/",
        """function __checkSequenceConcatenation(left, right) {
  if (left + right > __repeatSequenceLimit) {
    throw new RangeError('Sequence concatenation resource limit exceeded');
  }
/*__RESERVE_CONCAT__*/}
""",
    )
    .replace(
        "/*__CONCAT_BEFORE__*/",
        "{\n    __checkSequenceConcatenation(a.length, b.length);\n    ",
    )
    .replace("/*__CONCAT_AFTER__*/", "\n  }")
    .replace("/*__TEXT_COMPARE__*/", _JS_TEXT_COMPARISON)
    .replace("/*__SHIELD_TEXT_ORDER__*/", "")
    .replace("/*__SET_EQUALITY__*/", "return __equalSets(a, b);")
    .replace("instanceof Set", "instanceof __GuestSet")
    + _JS_ORDERED_SET
    + _JS_TEXT_ORDER
)
_JS_PRIMITIVES = _plain_integer_arithmetic(
    _JS_PRIMITIVES_WITH_CONCAT.replace("/*__RESERVE_REPEAT__*/", "")
    .replace("/*__RESERVE_CONCAT__*/", "")
    .replace("/*__TEXT_PAIR_STEP__*/", "")
    .replace("/*__CHECK_SEQUENCE_PAIR__*/", "")
)
_JS_GOVERNED_PRIMITIVES = (
    _JS_PRIMITIVES_WITH_CONCAT.replace(
        "/*__INTEGER_LIMIT_HELPERS__*/",
        _JS_INTEGER_LIMIT_HELPERS.replace("/*__INTEGER_BITS_ENV__*/", INTEGER_BITS_ENV)
        .replace("/*__DEFAULT_MAX_INTEGER_BITS__*/", str(DEFAULT_MAX_INTEGER_BITS))
        .replace("/*__MAX_INTEGER_BITS__*/", str(MAX_INTEGER_BITS))
        .replace("/*__INTEGER_LIMIT_ERROR__*/", json.dumps(INTEGER_BIT_LIMIT_ERROR)),
    )
    .replace(
        "/*__RESERVE_REPEAT__*/", "__reserveSequenceUnits(count * a.length);\n    "
    )
    .replace("/*__RESERVE_CONCAT__*/", "  __reserveSequenceUnits(left + right);\n")
    .replace(
        "/*__TEXT_PAIR_STEP__*/",
        "    if ((compared++ & 255) === 0) __step('string comparison');\n",
    )
    .replace("/*__CHECK_SEQUENCE_PAIR__*/", _JS_CHECK_SEQUENCE_PAIR)
    .replace("quoted = false", "quoted = true")
    .replace("/*__INTEGER_LIMIT_NEGATION__*/", "  __checkIntegerWidth(v);\n")
    .replace("/*__INTEGER_LIMIT_OPERANDS__*/", _JS_INTEGER_LIMIT_OPERANDS)
    .replace("/*__INTEGER_ARITHMETIC_RESULTS__*/", _JS_BOUNDED_ARITHMETIC_RESULTS)
    + _JS_SEQUENCE_COMPARISON
)

# The shield v1 compiler must reproduce its previously signed artifact bytes.
_JS_SHIELD_TEXT_ORDER = """  if (['<','<=','>','>='].includes(op) && typeof a === 'string' && typeof b === 'string') {
    const aa = Array.from(a, ch => ch.codePointAt(0)), bb = Array.from(b, ch => ch.codePointAt(0));
    let comparison = 0, i = 0;
    while (i < aa.length && i < bb.length && aa[i] === bb[i]) i++;
    comparison = i < aa.length && i < bb.length ? Math.sign(aa[i] - bb[i]) : Math.sign(aa.length - bb.length);
    return op === '<' ? comparison < 0 : op === '<=' ? comparison <= 0 : op === '>' ? comparison > 0 : comparison >= 0;
  }
"""
_JS_SHIELD_PRIMITIVES = _plain_integer_arithmetic(
    (_JS_PRIMITIVES_TEMPLATE + SHIELD_V1_DECIMAL_RUNTIME)
    .replace("/*__SEQUENCE_RESULT_LIMIT__*/", "1000000")
    .replace("/*__RESERVE_REPEAT__*/", "")
    .replace("/*__TEXT_COMPARE__*/", "")
    .replace("/*__SHIELD_TEXT_ORDER__*/", _JS_SHIELD_TEXT_ORDER)
    .replace("/*__CONCAT_HELPER__*/", "")
    .replace("/*__CONCAT_BEFORE__*/", "")
    .replace("/*__CONCAT_AFTER__*/", "")
    .replace(
        "/*__SET_EQUALITY__*/",
        "const keys = new Set(Array.from(b, __setKey));\n"
        "    return Array.from(a).every(value => keys.has(__setKey(value)));",
    )
)


def _shield_javascript(
    body: ShieldBody, policy: str, *, context_schema: ContextSchema | None = None
) -> str:
    import hashlib

    from utf.thirsty_lang.js_policy import validate_js_policy
    from utf.thirsty_lang.shield_node import shield_channel

    validate_js_policy(policy, context_schema=context_schema)
    digest = hashlib.sha256(policy.encode("utf-8")).hexdigest()
    lines = [
        f"// Shield stdout v1 policy SHA-256: {digest}",
        _JS_SHIELD_PRIMITIVES,
        shield_channel(
            release=bool(body.releases),
            report=bool(body.reports),
            file=bool(body.file_reads),
        ),
    ]
    if context_schema is not None:
        lines.insert(
            1, f"// Shield stdout v1 context schema {context_schema.fingerprint()}"
        )
    for stmt in body.statements:
        if id(stmt) in body.file_reads:
            lines.append(
                f"__shield('capture-file', {json.dumps(body.file_reads[id(stmt)])});"
            )
        elif isinstance(stmt, VariableDecl):
            _js_stmt(stmt, lines)
        elif isinstance(stmt, PourStmt):
            text = json.dumps(public_record(stmt))
            lines.extend([f"__shield('check', {text});", f"__shield('write', {text});"])
        elif id(stmt) in body.releases:
            selectors = json.dumps("\0".join(body.releases[id(stmt)]))
            lines.append(f"__shield('release', {selectors});")
        elif id(stmt) in body.file_releases:
            selectors = json.dumps("\0".join(body.file_releases[id(stmt)]))
            lines.append(f"__shield('release-file', {selectors});")
        elif id(stmt) in body.reports:
            selectors = json.dumps(body.reports[id(stmt)].wire_payload())
            lines.append(f"__shield('report', {selectors});")
        else:
            lines.append("__shield('surrender');")
    return "\n".join(lines)


def _js_name(name: str) -> str:
    # Source identifiers cannot collide with JS keywords or target helpers.
    return "thirst_" + name.encode("utf-8").hex()


def _js_expression(
    expr,
    names: dict[str, str] | None = None,
    *,
    guarded=False,
    contracts=None,
    contract_for=None,
    pure=False,
) -> str:
    """Convert a Thirsty-Lang expression to JS."""
    code = _js_expression_value(
        expr,
        names,
        guarded=guarded,
        contracts=contracts,
        contract_for=contract_for,
        pure=pure,
    )
    if guarded:
        return mark_js_expression(
            f"(__step('{expr.span[0]}:{expr.span[1]}'), {code})", expr.span
        )
    return code


def _js_expression_value(
    expr, names: dict[str, str] | None, *, guarded, contracts, contract_for, pure
) -> str:
    def emit(child) -> str:
        return _js_expression(
            child,
            names,
            guarded=guarded,
            contracts=contracts,
            contract_for=contract_for,
            pure=pure,
        )

    if isinstance(expr, IntLiteral):
        return f"{expr.value}n"
    elif isinstance(expr, FloatLiteral):
        return json.dumps(expr.value)
    elif isinstance(expr, StringLiteral):
        return json.dumps(expr.value)
    elif isinstance(expr, BoolLiteral):
        return "true" if expr.value else "false"
    elif isinstance(expr, NoneLiteral):
        return "null"
    elif isinstance(expr, Identifier):
        if expr.name == "__error__":
            raise ValueError("JS target rejects the reserved error identifier")
        return (names or {}).get(expr.name, _js_name(expr.name))
    elif isinstance(expr, ArrayLiteral):
        elements: Iterable[Expr] = expr.elements
        if guarded:
            instruction = contract_for(
                expr, None, instruction_type=ReservoirLiteralInstruction
            )
            elements = instruction.elements
        return "[" + ", ".join(emit(element) for element in elements) + "]"
    elif guarded and isinstance(
        expr, (ReservoirComprehension, SetComprehension, DictComprehension)
    ):
        instruction = contract_for(
            expr,
            None,
            instruction_type={
                ReservoirComprehension: ReservoirComprehensionInstruction,
                SetComprehension: SetComprehensionInstruction,
                DictComprehension: DictComprehensionInstruction,
            }[type(expr)],
        )
        loc = f"{expr.span[0]}:{expr.span[1]}"
        base_binding = f"__comprehension_{expr.span[0]}_{expr.span[1]}"
        local_names = dict(names or {})
        local_contracts = dict(contracts or {})

        def emit_iteration(child):
            return _js_expression(
                child,
                local_names,
                guarded=True,
                contracts=local_contracts,
                contract_for=contract_for,
                pure=pure,
            )

        loops = []
        for index, clause in enumerate(instruction.clauses):
            iterable = (
                emit(clause.iterable) if index == 0 else emit_iteration(clause.iterable)
            )
            binding = base_binding if index == 0 else f"{base_binding}_{index}"
            local_names[clause.variable] = binding
            local_contracts[clause.variable] = None
            condition = (
                f"if (__truth({emit_iteration(clause.condition)})) "
                if clause.condition is not None
                else ""
            )
            loops.append(
                f"for (const {binding} of __iterate({iterable}, '{loc}')) {{ "
                f"__step('{loc}'); {condition}"
            )
        loop = "".join(loops)
        close = "} " * len(loops)
        reservoir = isinstance(instruction, ReservoirComprehensionInstruction)
        size = "__items.length" if reservoir else "__entries"
        guard = f"__reserveProjection({size}, '{loc}'); "
        if isinstance(instruction, SetComprehensionInstruction):
            member = emit_iteration(instruction.projection)
            return (
                f"__makeSet((function* () {{ let __entries = 0; {loop}{{ {guard}"
                f"__entries++; yield {member}; }} {close}}})(), '{loc}')"
            )
        if isinstance(instruction, DictComprehensionInstruction):
            key = emit_iteration(instruction.key)
            value = emit_iteration(instruction.value)
            return (
                f"__dict((function* () {{ let __entries = 0; {loop}{{ {guard}"
                f"__entries++; yield [() => {key}, () => {value}]; }} "
                f"{close}}})(), '{loc}')"
            )
        return (
            f"(() => {{ const __items = []; "
            f"{loop}{{ {guard}__items.push({emit_iteration(instruction.projection)}); }} "
            f"{close}return __items; }})()"
        )
    elif guarded and isinstance(expr, LambdaExpr):
        lines = ["(() => {"]
        _js_function(
            expr,
            lines,
            1,
            binding="__lambda",
            contracts=contracts,
            names=names,
            contract_for=contract_for,
            pure=pure,
        )
        lines.extend(["  return __lambda;", "})()"])
        return "\n".join(lines)
    elif guarded and isinstance(expr, ResultLiteral):
        instruction = contract_for(
            expr, None, instruction_type=ResultLiteralInstruction
        )
        variant = "true" if instruction.is_ok else "false"
        return f"__makeResult({variant}, {emit(instruction.value)})"
    elif guarded and isinstance(expr, QuenchedLiteral):
        instruction = contract_for(
            expr, None, instruction_type=QuenchedLiteralInstruction
        )
        payload = "null" if instruction.value is None else emit(instruction.value)
        return f"new __GuestDictionary([['type', {json.dumps(instruction.type_tag)}], ['value', {payload}]])"
    elif guarded and isinstance(expr, FloodExpr):
        instruction = contract_for(expr, None, instruction_type=FloodInstruction)
        return f"__flood({emit(instruction.target)})"
    elif guarded and isinstance(expr, DripExpr):
        instruction = contract_for(expr, None, instruction_type=DripInstruction)
        return f"__drip({emit(instruction.target)})"
    elif guarded and isinstance(expr, EvaporateExpr):
        instruction = contract_for(expr, None, instruction_type=EvaporateInstruction)
        loc = f"{expr.span[0]}:{expr.span[1]}"
        return f"__evaporate({emit(instruction.target)}, '{loc}')"
    elif guarded and isinstance(expr, CondenseExpr):
        instruction = contract_for(expr, None, instruction_type=CondenseInstruction)
        return f"__condense({emit(instruction.target)})"
    elif isinstance(expr, DictLiteral):
        loc = f"{expr.span[0]}:{expr.span[1]}"
        items: Iterable[tuple[Expr, Expr]] = expr.items
        if guarded:
            instruction = contract_for(
                expr, None, instruction_type=DictLiteralInstruction
            )
            items = ((entry.key, entry.value) for entry in instruction.entries)
        entries = ", ".join(
            f"[() => {emit(key)}, () => {emit(value)}]" for key, value in items
        )
        return f"__dict([{entries}], '{loc}')"
    elif isinstance(expr, SliceExpr) and guarded:
        instruction = contract_for(expr, None, instruction_type=SliceInstruction)
        loc = f"{expr.span[0]}:{expr.span[1]}"
        bounds = ", ".join(
            "null" if bound is None else emit(bound) for bound in instruction.bounds
        )
        return f"__slice({emit(instruction.receiver)}, {bounds}, '{loc}')"
    elif isinstance(expr, Subscript):
        receiver, index_expr = expr.obj, expr.index
        if guarded:
            instruction = contract_for(expr, None, instruction_type=IndexInstruction)
            receiver, index_expr = instruction.receiver, instruction.index
        loc = f"{expr.span[0]}:{expr.span[1]}"
        return f"__get({emit(receiver)}, {emit(index_expr)}, '{loc}')"
    elif isinstance(expr, MemberAccess):
        receiver, member = expr.obj, expr.member
        if guarded:
            instruction = contract_for(expr, None, instruction_type=MemberInstruction)
            receiver, member = instruction.receiver, instruction.member
        loc = f"{expr.span[0]}:{expr.span[1]}"
        return f"__member({emit(receiver)}, {json.dumps(member)}, '{loc}')"
    elif guarded and isinstance(expr, CombineExpr):
        instruction = contract_for(expr, None, instruction_type=CombineInstruction)
        if instruction.operator not in {"^", "||"}:
            raise ValueError("Invalid combine operator")
        loc = f"{expr.span[0]}:{expr.span[1]}"
        return (
            f"__combine({json.dumps(instruction.operator)}, "
            f"{emit(instruction.left)}, {emit(instruction.right)}, '{loc}')"
        )
    elif guarded and isinstance(expr, CascadeCall):
        return emit(expr.expr)
    elif guarded and isinstance(expr, TypeTest):
        instruction = contract_for(expr, None, instruction_type=TypeTestInstruction)
        contract, readiness = contract_for(instruction, None)
        loc = f"{expr.span[0]}:{expr.span[1]}"
        value = emit(instruction.value)
        if readiness is not None:
            return (
                f"__fountainTypeTest({value}, {json.dumps(contract)}, "
                f"{json.dumps(loc)}, () => {readiness})"
            )
        return f"__typeTest({value}, {json.dumps(contract)}, {json.dumps(loc)})"
    elif guarded and isinstance(expr, GuardExpr):
        instruction = contract_for(
            expr, None, instruction_type=GuardExpressionInstruction
        )
        return f"(__truth({emit(instruction.condition)}) ? {emit(instruction.value)} : null)"
    elif guarded and isinstance(expr, (PipeExpr, PipelineExpr)):
        loc = f"{expr.span[0]}:{expr.span[1]}"
        instruction = contract_for(expr, None, instruction_type=PipelineInstruction)
        fallback = "value" if instruction.return_input else "stage"
        # The two argument expressions are evaluated once, left-to-right.
        return (
            "((value, stage) => typeof stage === 'function' "
            f"? __call(stage, [value], '{loc}') : {fallback})"
            f"({emit(instruction.value)}, {emit(instruction.stage)})"
        )
    elif isinstance(expr, BinaryOp):
        if guarded:
            instruction = contract_for(expr, None, instruction_type=BinaryInstruction)
            operator = instruction.operator
            left_operand, right_operand = instruction.left, instruction.right
        else:
            operator = expr.op
            left_operand, right_operand = expr.left, expr.right
        op_map = {
            TokenType.PLUS: "+",
            TokenType.MINUS: "-",
            TokenType.STAR: "*",
            TokenType.SLASH: "/",
            TokenType.PERCENT: "%",
            TokenType.EQEQ: "==",
            TokenType.NE: "!=",
            TokenType.LT: "<",
            TokenType.GT: ">",
            TokenType.LE: "<=",
            TokenType.GE: ">=",
            TokenType.AND: "&&",
            TokenType.OR: "||",
        }
        if operator not in op_map:
            raise ValueError(f"JS target does not support operator {operator.name}")
        left, right = emit(left_operand), emit(right_operand)
        if operator in {TokenType.AND, TokenType.OR}:
            choice = (
                f"__truth(v) ? {right} : v"
                if operator is TokenType.AND
                else f"__truth(v) ? v : {right}"
            )
            return f"((v) => {choice})({left})"
        return f"__binary({json.dumps(op_map[operator])}, {left}, {right})"
    elif isinstance(expr, UnaryOp):
        if guarded:
            instruction = contract_for(expr, None, instruction_type=UnaryInstruction)
            operator, operand = instruction.operator, instruction.operand
        else:
            operator, operand = expr.op, expr.operand
        if operator == TokenType.MINUS:
            return f"__neg({emit(operand)})"
        if operator == TokenType.NOT:
            return f"(!__truth({emit(operand)}))"
        raise ValueError(f"JS target does not support unary operator {operator.name}")
    elif isinstance(expr, (CallExpr, NewExpr)):
        if guarded:
            instruction = contract_for(expr, None, instruction_type=CallInstruction)
            target = instruction.callee
            callee = (
                (names or {}).get(target, _js_name(target))
                if isinstance(target, str)
                else emit(target)
            )
            args = ", ".join(emit(arg) for arg in instruction.arguments)
            loc = f"{expr.span[0]}:{expr.span[1]}"
            names_arg = (
                f", {json.dumps(instruction.argument_names)}"
                if instruction.argument_names
                else ""
            )
            return f"__call({callee}, [{args}], '{loc}'{names_arg})"
        if isinstance(expr, NewExpr):
            callee = (names or {}).get(expr.class_name, _js_name(expr.class_name))
        else:
            callee = emit(expr.callee)
        args = ", ".join(emit(arg) for arg in expr.args)
        return f"{callee}({args})"
    raise ValueError(f"JS target does not support expression {type(expr).__name__}")


def _js_receiver_parameter(params):
    return params[0][0] if params and params[0][0] in ("self", "this") else None


def _js_parameter_defaults(
    stmt,
    lines,
    prefix,
    binding,
    names,
    parameter_names,
    param_bindings,
    required,
    *,
    contract_for,
):
    # Each thunk sees the declaring scope and only the earlier parameters.
    defaults = []
    for index, default in enumerate(stmt.defaults, required):
        thunk = f"__default_{binding}_{index}"
        earlier = dict(
            zip(parameter_names[:index], param_bindings[:index], strict=True)
        )
        previous = ", ".join(param_bindings[:index])
        expression = _js_expression(
            default,
            {**(names or {}), **earlier},
            guarded=True,
            contract_for=contract_for,
        )
        lines.append(f"{prefix}const {thunk} = ({previous}) => {expression};")
        defaults.append((param_bindings[index], thunk, previous))
    return defaults


def _js_initialize_parameters(
    lines, prefix, param_bindings, required, defaults, *, effect_free=False
):
    if defaults:
        lines.append(
            f"{prefix}  if (arguments.length < {required} || arguments.length > {len(param_bindings)}) "
            "throw new Error('Argument count mismatch');"
        )
    else:
        lines.append(
            f"{prefix}  if (arguments.length !== {len(param_bindings)}) throw new Error('Argument count mismatch');"
        )
    for param, thunk, previous in defaults:
        evaluate = f"{thunk}({previous})"
        if effect_free:
            evaluate = f"__inMode(false, false, () => {evaluate}, new Set())"
        lines.append(f"{prefix}  if ({param} === undefined) {param} = {evaluate};")


def _js_parameter_contracts(stmt, params, lines, prefix, contract_for):
    contracts = {
        name: contract_for(stmt, annotation, field=True) if annotation else None
        for name, annotation in params
    }
    arguments = [
        f"[{_js_name(name)}, {json.dumps(contract)}]"
        for name, contract in contracts.items()
        if contract is not None
    ]
    if arguments:
        loc = f"{stmt.span[0]}:{stmt.span[1]}"
        lines.append(f"{prefix}  __bindValues([{', '.join(arguments)}], '{loc}');")
    return contracts


def _js_function(
    stmt, lines, indent, *, binding, contracts, names, contract_for, pure, receiver=None
):
    """Lower a callable in its current lexical and authority context."""
    from utf.thirsty_lang.js_host import bind_expression

    prefix = "  " * indent
    guarded = contracts is not None
    governed = isinstance(stmt, GovernedFunctionDecl)
    receiver_name = (
        _js_receiver_parameter(stmt.params) if receiver is not None else None
    )
    explicit = stmt.params[1:] if receiver_name else stmt.params
    parameter_names = [name for name, _ in explicit]
    param_bindings = [_js_name(name) for name in parameter_names]
    params = ", ".join(param_bindings)
    required = len(param_bindings) - len(stmt.defaults)
    record_signature = guarded and contract_for(stmt, None, use_callable_metadata=True)
    if len(parameter_names) != len(set(parameter_names)):
        raise ValueError("JS target rejects duplicate parameter names")

    if receiver is not None:
        names = {**(names or {}), "this": receiver, receiver_name or "this": receiver}
        contracts = {**contracts, "this": None, receiver_name or "this": None}
    defaults = _js_parameter_defaults(
        stmt,
        lines,
        prefix,
        binding,
        names,
        parameter_names,
        param_bindings,
        required,
        contract_for=contract_for,
    )
    capture = "__captureMode(" if guarded else ""
    lines.append(f"{prefix}const {binding} = {capture}function({params}) {{")
    _js_initialize_parameters(
        lines,
        prefix,
        param_bindings,
        required,
        defaults,
        effect_free=receiver is not None,
    )

    local = None
    body_names = None
    result_contract = None
    param_contracts = []
    if guarded:
        local = dict(contracts)
        body_names = {
            **(names or {}),
            **dict(zip(parameter_names, param_bindings, strict=True)),
        }
        annotations = _js_parameter_contracts(
            stmt, explicit, lines, prefix, contract_for
        )
        local.update(annotations)
        param_contracts = [annotation or "Any" for annotation in annotations.values()]
        if not isinstance(stmt, MorphDef) and stmt.return_type:
            result_contract = contract_for(stmt, stmt.return_type, field=True)

    def predicates(phase, names_at_boundary, types_at_boundary):
        entry = phase == "entry"
        items = (
            (
                ("precondition", stmt.requires_expr)
                if entry
                else ("postcondition", stmt.ensures_expr)
            ),
            (f"invariant ({phase})", stmt.invariant_expr),
        )
        parts = [
            f"[{json.dumps(label)}, () => "
            f"{_js_expression(expr, names_at_boundary, guarded=True, contracts=types_at_boundary, contract_for=contract_for, pure=pure)}]"
            for label, expr in items
            if expr is not None
        ]
        return "[" + ", ".join(parts) + "]"

    if governed:
        # Snapshot the receiver and declared arguments. A later exit snapshot binds the reserved
        # result in the declaration environment, outside all body scopes.
        assert body_names is not None and local is not None
        predicate_names = dict(body_names)
        predicate_types = dict(local)
        if "result" in parameter_names:
            lines.append(
                f"{prefix}  __failTerminal('Governance denied: reserved result parameter', 2);"
            )
        entry_bindings = list(zip(parameter_names, param_bindings, strict=True))
        if receiver is not None:
            entry_bindings.insert(0, (receiver_name or "this", receiver))
        entries = ", ".join(
            f"[{json.dumps(name)}, {param}]" for name, param in entry_bindings
        )
        lines.append(f"{prefix}  const __governedArguments = new Map([{entries}]);")
        entry = predicates("entry", predicate_names, predicate_types)
        lines.append(
            f"{prefix}  const __callContext = __governedChecks(__governedArguments, 'entry', {entry});"
        )
        lines.append(
            f"{prefix}  __broker('governed-call', {{name: {json.dumps(stmt.name)}, value: __callContext}});"
        )

    generator = isinstance(stmt, (GeneratorDecl, GeneratorExpr))
    body_indent = indent + 1
    if generator:
        lines.append(
            f"{prefix}  const __returned = __makeGenerator(function*(__cursor) {{"
        )
        body_indent += 1
    elif governed or result_contract is not None:
        # Complete the body and its finalizers before validating a return.
        lines.append(f"{prefix}  const __returned = (() => {{")
        body_indent += 1
    body_prefix = "  " * body_indent
    if guarded:
        lines.append(f"{body_prefix}let __result = null;")
    _js_stmt_body(
        stmt.body,
        lines,
        indent=body_indent,
        contracts=local,
        names=body_names,
        contract_for=contract_for,
        pure=pure,
        in_function=True,
        in_generator=generator,
        completion="__result" if guarded else None,
    )
    fallback = "__result" if guarded else "null"
    lines.append(f"{body_prefix}return {fallback};")
    if generator:
        lines.append(f"{prefix}  }});")
        checked = bind_expression("__returned", result_contract, stmt.span)
        lines.append(f"{prefix}  return {checked};")
    elif governed or result_contract is not None:
        lines.append(f"{prefix}  }})();")
        checked = bind_expression("__returned", result_contract, stmt.span)
        if governed:
            lines.append(f"{prefix}  const __checkedResult = {checked};")
            lines.append(
                f"{prefix}  __governedArguments.set('result', __checkedResult);"
            )
            predicate_names["result"] = "__checkedResult"
            predicate_types["result"] = result_contract
            exit_checks = predicates("exit", predicate_names, predicate_types)
            lines.append(
                f"{prefix}  __governedChecks(__governedArguments, 'exit', {exit_checks});"
            )
            lines.append(f"{prefix}  return __checkedResult;")
        else:
            lines.append(f"{prefix}  return {checked};")
    effects = contract_for(stmt, None, use_effect_bound=True) if guarded else None
    if effects is not None:
        bounds = json.dumps(sorted(effects))
        lines.append(f"{prefix}}}, {bounds});")
    else:
        lines.append(prefix + ("});" if guarded else "};"))
    if guarded:
        parameters = json.dumps(parameter_names)
        lines.append(
            f"{prefix}__callParameters.set({binding}, [{parameters}, {required}]);"
        )
        if record_signature:
            signature = ("Callable", result_contract or "Any", *param_contracts)
            lines.append(
                f"{prefix}__callableSignatures.set({binding}, {json.dumps(signature)});"
            )


def _js_fountain(stmt, lines, indent, *, binding, contracts, names, contract_for, pure):
    """Lower a private receiver and its bound methods inside a captured constructor."""
    prefix = "  " * indent
    inner = prefix + "  "
    loc = f"{stmt.span[0]}:{stmt.span[1]}"
    index = contract_for(stmt, None, use_module_index=True)
    tag = _js_fountain_tag(stmt, index)
    receiver = f"__receiver_{stmt.span[0]}_{stmt.span[1]}"
    initializer = next(
        (method for method in stmt.methods if method.name == "init"), None
    )
    params = initializer.params if initializer else []
    if _js_receiver_parameter(params):
        params = params[1:]
    parameter_names = [name for name, _ in params]
    param_bindings = [_js_name(name) for name in parameter_names]
    required = len(params) - (len(initializer.defaults) if initializer else 0)
    defaults = (
        _js_parameter_defaults(
            initializer,
            lines,
            prefix,
            binding,
            names,
            parameter_names,
            param_bindings,
            required,
            contract_for=contract_for,
        )
        if initializer
        else []
    )

    # Keep constructor formal bindings separate from the declaring scope seen
    # by field defaults and methods, including when names overlap.
    constructor_args = ", ".join(param_bindings)
    lines.append(f"{prefix}const {binding} = __captureMode(function (...__provided) {{")
    if initializer:
        lines.append(f"{inner}const __completed = (function({constructor_args}) {{")
        _js_initialize_parameters(
            lines, inner, param_bindings, required, defaults, effect_free=True
        )
        constructor_types = _js_parameter_contracts(
            initializer, params, lines, inner, contract_for
        )
        lines.append(f"{inner}  return [{constructor_args}];")
        lines.append(f"{inner}}})(...__provided);")
    else:
        _js_initialize_parameters(lines, prefix, [], 0, [])
        constructor_types = {}

    fields = [
        (field[0], contract_for(stmt, field[1], field=True)) for field in stmt.fields
    ]
    entries = ", ".join(json.dumps(part) for part in (stmt.name, tag, fields, loc))
    lines.append(f"{inner}const {receiver} = __newFountain({entries});")
    if isinstance(stmt, IterableFountainDecl):
        lines.append(f"{inner}__iterableFountains.add({receiver});")
    call_init = None
    for slot, method in enumerate(stmt.methods):
        function = f"__method_{slot}"
        _js_function(
            method,
            lines,
            indent + 1,
            binding=function,
            contracts=contracts,
            names=names,
            contract_for=contract_for,
            pure=pure,
            receiver=receiver,
        )
        lines.append(
            f"{inner}__addFountainMethod({receiver}, {json.dumps(method.name)}, {function}, '{loc}');"
        )
        if method is initializer:
            call_init = function
    field_names = {**(names or {}), "this": receiver}
    for field in stmt.fields:
        default = field[2] if len(field) > 2 else None
        if default is not None:
            value = _js_expression(
                default,
                field_names,
                guarded=True,
                contracts=contracts,
                contract_for=contract_for,
                pure=pure,
            )
            lines.append(
                f"{inner}__setMember({value}, {receiver}, {json.dumps(field[0])}, '{loc}');"
            )
    if call_init is not None:
        lines.append(f"{inner}__call({call_init}, __completed, '{loc}');")
    lines.append(f"{inner}return {receiver};")
    lines.append(f"{prefix}}});")
    lines.append(
        f"{prefix}__callParameters.set({binding}, [{json.dumps(parameter_names)}, {required}]);"
    )
    readiness = contract_for(stmt, None, use_fountain_readiness=True)
    if readiness is not None:
        # Keep this marker in the declaring scope, including anonymous bodies.
        lines.append(f"{prefix}const {readiness} = true;")
        lines.append(f"{prefix}__typeTestNominals.add({json.dumps(tag)});")
    if contract_for(stmt, None, use_callable_metadata=True):
        signature = [
            "Callable",
            "Any",
            *(t or "Any" for t in constructor_types.values()),
        ]
        lines.append(
            f"{prefix}__callableSignatures.set({binding}, {json.dumps(signature)});"
        )


def _js_stmt(stmt, lines, indent=0, **context):
    start = len(lines)
    _emit_js_stmt(stmt, lines, indent, **context)
    if context.get("contracts") is not None:
        mark_js_lines(
            lines, start, span=stmt.span, statement=not isinstance(stmt, BlockStmt)
        )


def _emit_js_stmt(
    stmt,
    lines,
    indent=0,
    *,
    contracts=None,
    names=None,
    contract_for=None,
    pure=False,
    in_function=False,
    in_generator=False,
    completion=None,
    loop_result=None,
):
    """Convert a Thirsty-Lang statement to JS."""
    from utf.thirsty_lang.effect_instructions import (
        ImportModule,
        ReadStdin,
        WriteStdout,
    )
    from utf.thirsty_lang.js_host import bind_expression

    prefix = "  " * indent
    loc = f"{stmt.span[0]}:{stmt.span[1]}"
    remember = f"{completion} = " if completion is not None else ""

    def emit(expr):
        return _js_expression(
            expr,
            names,
            guarded=contracts is not None,
            contracts=contracts,
            contract_for=contract_for,
            pure=pure,
        )

    def scoped(
        body,
        name=None,
        binding=None,
        *,
        result_slot=completion,
        level=indent + 1,
        transfer_slot=loop_result,
        generator_body=in_generator,
        payload_names=(),
    ):
        child_names = dict(names or {})
        child_contracts = dict(contracts)
        if name is not None:
            child_names[name] = binding
            child_contracts[name] = None
        for slot, local in enumerate(payload_names):
            temporary = f"__casePayload{slot}"
            lines.append(f"{'  ' * level}const {temporary} = __payload[{slot}];")
            child_names[local] = temporary
            child_contracts[local] = None
        _js_stmt_body(
            body,
            lines,
            level,
            contracts=child_contracts,
            names=child_names,
            contract_for=contract_for,
            pure=pure,
            in_function=in_function,
            in_generator=generator_body,
            completion=result_slot,
            loop_result=transfer_slot,
        )

    if contracts is not None:
        lines.append(f"{prefix}__step('{loc}');")
    if completion is not None and isinstance(
        stmt,
        (
            VariableDecl,
            SymbolStmt,
            IfStmt,
            MatchStmt,
            WhileStmt,
            CStyleForStmt,
            ForStmt,
            TimesStmt,
            BlockStmt,
            PourStmt,
            SpillageStmt,
            CleanupStmt,
        ),
    ):
        # These statements can finish without producing a value.
        lines.append(f"{prefix}{remember}null;")
    if isinstance(stmt, ExprStmt) or (
        contracts is not None and isinstance(stmt, CascadeCall)
    ):
        lines.append(f"{prefix}{remember}{emit(stmt.expr)};")
    elif type(stmt) in (
        FunctionDecl,
        GovernedFunctionDecl,
        GeneratorDecl,
        MorphDef,
    ) and (contracts is not None or not in_function):
        # Initialize in source order and expose the declaration to its own body.
        binding = _js_name(stmt.name)
        if names is not None:
            binding = f"__local_{stmt.span[0]}_{stmt.span[1]}"
            names[stmt.name] = binding
            contracts[stmt.name] = None
        _js_function(
            stmt,
            lines,
            indent,
            binding=binding,
            contracts=contracts,
            names=names,
            contract_for=contract_for,
            pure=pure,
        )
        if completion is not None:
            lines.append(f"{prefix}{remember}{binding};")
    elif isinstance(stmt, ClassDecl) and contracts is not None:
        binding = _js_name(stmt.name)
        if names is not None:
            binding = f"__local_{stmt.span[0]}_{stmt.span[1]}"
            names[stmt.name] = binding
            contracts[stmt.name] = None
        _js_fountain(
            stmt,
            lines,
            indent,
            binding=binding,
            contracts=contracts,
            names=names,
            contract_for=contract_for,
            pure=pure,
        )
        if completion is not None:
            lines.append(f"{prefix}{remember}{binding};")
    elif isinstance(stmt, LoopControlStmt) and contracts is not None:
        instruction = contract_for(stmt, None, instruction_type=LoopTransferInstruction)
        if loop_result is not None:
            lines.append(f"{prefix}{loop_result} = null;")
        lines.append(f"{prefix}{instruction.operation};")
    elif isinstance(stmt, ReturnStmt):
        if not in_function:
            raise ValueError("JS target rejects top-level return")
        value = (
            contract_for(stmt, None, instruction_type=ReturnInstruction).value
            if contracts is not None
            else stmt.value
        )
        val = emit(value) if value is not None else "null"
        lines.append(f"{prefix}return {val};")
    elif isinstance(stmt, YieldStmt) and contracts is not None:
        instruction = contract_for(stmt, None, instruction_type=YieldInstruction)
        lines.append(f"{prefix}yield {emit(instruction.value)};")
    elif contracts is not None and isinstance(stmt, ImportStmt):
        instruction = contract_for(stmt, None, instruction_type=ImportModule)
        binding = _js_name(instruction.binding)
        lines.append(
            f"{prefix}const {binding} = __importStdlib({json.dumps(instruction.requested_path)});"
        )
    elif contracts is not None and isinstance(stmt, SymbolStmt):
        symbol = contract_for(stmt, None, instruction_type=DeclareSymbol)
        binding = _js_name(symbol.name)
        if names is not None:
            binding = f"__local_{stmt.span[0]}_{stmt.span[1]}"
            names[symbol.name] = binding
            contracts[symbol.name] = None
        lines.append(f"{prefix}const {binding} = {json.dumps(symbol.name)};")
    elif isinstance(stmt, VariableDecl):
        if contracts is not None:
            declaration = contract_for(stmt, None, instruction_type=DeclareVariable)
            name, initializer, mutable = (
                declaration.name,
                declaration.initializer,
                declaration.mutable,
            )
            contract = (
                contract_for(declaration, None)
                if names is not None
                else contracts.get(name)
            )
        else:
            name, initializer, mutable = stmt.name, stmt.init_expr, stmt.is_mut
            contract = None

        # The initializer still sees the previous lexical binding.
        if contracts is not None and initializer is None:
            message = json.dumps(f"'strict' module requires '{name}' to be initialized")
            lines.append(f"{prefix}if (__strict) throw new Error({message});")
        binding = _js_name(name)
        recursive = isinstance(initializer, LambdaExpr)
        if names is not None:
            binding = f"__local_{stmt.span[0]}_{stmt.span[1]}"
            if recursive:
                # The callable body can see this binding when invoked.
                names[name] = binding
                contracts[name] = contract
        value = emit(initializer) if initializer is not None else "null"
        if names is not None and not recursive:
            names[name] = binding
            contracts[name] = contract
        if contracts is not None and initializer is not None:
            value = bind_expression(value, contract, stmt.span)
        kind = "let" if mutable else "const"
        lines.append(f"{prefix}{kind} {binding} = {value};")
    elif contracts is not None and isinstance(stmt, AssignStmt):
        assignment = contract_for(stmt, None, instruction_type=AssignValue)
        destination = assignment.destination
        value = emit(assignment.value)
        if isinstance(destination, Identifier):
            value = bind_expression(value, contracts.get(destination.name), stmt.span)
            target = _js_expression(destination, names)
            lines.append(f"{prefix}{remember}{target} = {value};")
        elif isinstance(destination, MemberDestination):
            receiver = emit(destination.receiver)
            name = json.dumps(destination.name)
            lines.append(
                f"{prefix}{remember}__setMember({value}, {receiver}, {name}, '{loc}');"
            )
        else:
            assert isinstance(destination, IndexDestination)
            receiver = emit(destination.receiver)
            key = emit(destination.key)
            lines.append(
                f"{prefix}{remember}__set({value}, {receiver}, {key}, '{loc}');"
            )
    elif isinstance(stmt, AssignStmt) and isinstance(stmt.target, Identifier):
        value = emit(stmt.value)
        target = _js_expression(stmt.target, names)
        lines.append(f"{prefix}{remember}{target} = {value};")
    elif contracts is not None and isinstance(stmt, IfStmt):
        instruction = contract_for(stmt, None, instruction_type=BranchInstruction)
        lines.append(f"{prefix}if (__truth({emit(instruction.condition)})) {{")
        scoped(instruction.then_body)
        if instruction.else_body is not None:
            lines.append(f"{prefix}}} else {{")
            scoped(instruction.else_body)
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, MatchStmt):
        instruction = contract_for(stmt, None, instruction_type=MatchInstruction)
        use_payload = any(
            case.bindings is not None for case in instruction.cases
        ) or contract_for(stmt, None, use_payload_enums=True)
        lines.append(f"{prefix}{{")
        if use_payload:
            patterns = json.dumps(
                [
                    (
                        case.label,
                        len(case.bindings) if case.bindings is not None else None,
                    )
                    for case in instruction.cases
                ]
            )
            lines.append(
                f"{prefix}  const [__matched, __payload] = __matchPayloadEnum("
                f"{emit(instruction.subject)}, {emit(instruction.constructor)}, {patterns}, '{loc}');"
            )
        else:
            labels = json.dumps([case.label for case in instruction.cases])
            lines.append(
                f"{prefix}  const __matched = __matchEnum("
                f"{emit(instruction.subject)}, {emit(instruction.constructor)}, {labels}, '{loc}');"
            )
        for index, case in enumerate(instruction.cases):
            branch = "if" if index == 0 else "else if"
            lines.append(
                f"{prefix}  {branch} (__matched === {json.dumps(case.label)}) {{"
            )
            scoped(
                case.body,
                level=indent + 2,
                payload_names=tuple(name for name, _ in case.bindings or ()),
            )
            lines.append(f"{prefix}  }}")
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, WhileStmt):
        instruction = contract_for(stmt, None, instruction_type=WhileInstruction)
        lines.append(f"{prefix}while (__truth({emit(instruction.condition)})) {{")
        lines.append(f"{prefix}  __step('{loc}');")
        scoped(instruction.body, transfer_slot=completion)
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, CStyleForStmt):
        instruction = contract_for(stmt, None, instruction_type=CStyleForInstruction)
        # A JS for update runs after the guest finally blocks on continue.
        # It uses the loop-header scope, including the initializer binding.
        loop_names = dict(names or {})
        loop_contracts = dict(contracts)
        context = {
            "names": loop_names,
            "contracts": loop_contracts,
            "contract_for": contract_for,
            "pure": pure,
            "in_function": in_function,
            "in_generator": in_generator,
        }
        lines.append(f"{prefix}{{")
        _js_stmt(instruction.initializer, lines, indent + 1, **context)
        condition = _js_expression(
            instruction.condition,
            loop_names,
            guarded=True,
            contracts=loop_contracts,
            contract_for=contract_for,
            pure=pure,
        )
        lines.append(f"{prefix}  for (; __truth({condition}); (() => {{")
        _js_stmt(
            instruction.update, lines, indent + 2, completion=completion, **context
        )
        lines.append(f"{prefix}  }})()) {{")
        lines.append(f"{prefix}    __step('{loc}');")
        _js_stmt_body(
            instruction.body,
            lines,
            indent + 2,
            completion=completion,
            loop_result=completion,
            **context,
        )
        lines.extend([f"{prefix}  }}", f"{prefix}}}"])
    elif contracts is not None and isinstance(stmt, ForStmt):
        instruction = contract_for(stmt, None, instruction_type=ForEachInstruction)
        binding = f"__loop_{stmt.span[0]}_{stmt.span[1]}"
        lines.append(
            f"{prefix}for (const {binding} of __iterate({emit(instruction.iterable)}, '{loc}')) {{"
        )
        lines.append(f"{prefix}  __step('{loc}');")
        scoped(instruction.body, instruction.binding, binding, transfer_slot=completion)
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, TimesStmt):
        instruction = contract_for(stmt, None, instruction_type=TimesInstruction)
        remaining = f"__remaining_{stmt.span[0]}_{stmt.span[1]}"
        count = f"__timesCount({emit(instruction.count)}, '{loc}')"
        lines.append(
            f"{prefix}for (let {remaining} = {count}; {remaining} > 0n; --{remaining}) {{"
        )
        lines.append(f"{prefix}  __step('{loc}');")
        scoped(instruction.body, transfer_slot=completion)
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, BlockStmt):
        lines.append(f"{prefix}{{")
        scoped(stmt)
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, SpillageStmt):
        instruction = contract_for(stmt, None, instruction_type=SpillageInstruction)
        handler = instruction.handler
        start = "try " if handler is not None else ""
        lines.append(f"{prefix}{start}{{")
        scoped(instruction.body)
        if handler is not None:
            name = handler.binding
            lines.append(f"{prefix}}} catch (__caught) {{")
            closing = " || __cursor.closing" if in_generator else ""
            lines.append(
                f"{prefix}  if (__isTerminal(__caught){closing}) throw __caught;"
            )
            if completion is not None:
                lines.append(f"{prefix}  {remember}null;")
            binding = f"__error_{stmt.span[0]}_{stmt.span[1]}"
            if name is not None:
                lines.append(f"{prefix}  const {binding} = __caughtValue(__caught);")
            scoped(handler.body, name, binding)
        lines.append(f"{prefix}}}")
    elif contracts is not None and isinstance(stmt, CleanupStmt):
        instruction = contract_for(stmt, None, instruction_type=CleanupInstruction)
        skip = f"__skip_cleanup_{stmt.span[0]}_{stmt.span[1]}"
        lines.append(f"{prefix}let {skip} = false;")
        lines.append(f"{prefix}try {{")
        scoped(instruction.body)
        lines.extend(
            [
                f"{prefix}}} catch (__caught) {{",
                f"{prefix}  {skip} = __isTerminal(__caught);",
                f"{prefix}  throw __caught;",
                f"{prefix}}} finally {{",
                f"{prefix}  if (!{skip}) {{",
            ]
        )
        # Finalizer expressions do not replace the body's implicit result.
        scoped(
            instruction.finalizer,
            result_slot=None,
            level=indent + 2,
            generator_body=False,
        )
        lines.extend([f"{prefix}  }}", f"{prefix}}}"])
    elif contracts is not None and isinstance(stmt, ThrowStmt):
        instruction = contract_for(stmt, None, instruction_type=ThrowInstruction)
        lines.append(f"{prefix}__raiseGuest({emit(instruction.value)});")
    elif contracts is not None and isinstance(stmt, SipStmt):
        if pure:
            raise ValueError("I/O ('sip') is not allowed in a 'pure' module")
        instruction = contract_for(stmt, None, instruction_type=ReadStdin)
        binding_target = instruction.target
        value = bind_expression(
            f"__sip('{loc}')", contracts.get(binding_target.name), stmt.span
        )
        lines.append(
            f"{prefix}{remember}{_js_expression(binding_target, names)} = {value};"
        )
    elif contracts is not None and isinstance(stmt, PourStmt):
        if pure:
            raise ValueError("I/O ('pour') is not allowed in a 'pure' module")
        lines.append(
            f"{prefix}if (__pure) throw new Error('Output effects are not allowed in a pure module');"
        )
        instruction = contract_for(stmt, None, instruction_type=WriteStdout)
        action, _ = instruction.effect
        lines.append(f"{prefix}__broker('check-{action}');")
        lines.append(
            f"{prefix}__broker('{action}', {{text: __stdoutText({emit(instruction.value)})}});"
        )
    else:
        raise ValueError(f"JS target does not support statement {type(stmt).__name__}")


def _js_stmt_body(stmt, lines, indent=0, *, completion=None, **context):
    """Convert a block statement body to JS."""
    if isinstance(stmt, BlockStmt):
        if not stmt.statements:
            return
        for s in stmt.statements[:-1]:
            _js_stmt(s, lines, indent=indent, **context)
        _js_stmt(stmt.statements[-1], lines, indent, completion=completion, **context)
    else:
        _js_stmt(stmt, lines, indent, completion=completion, **context)


class _LLVMExpr:
    """Evaluate the closed signed-i32 scalar subset before emitting any IR.

    The target exposes only an entrypoint result, not callable language exports.
    Calls are confined to validated local function ASTs, with operation/depth
    budgets. Every evaluated intermediate must fit i32; no host code executes.
    """

    def __init__(self):
        self.body = []
        self.steps = 10000
        self.depth = 0
        self.functions = {}
        self.globals = {}

    def _tick(self):
        self.steps -= 1
        if self.steps < 0:
            raise ValueError("LLVM compile-time operation budget exceeded")

    @staticmethod
    def _checked(value):
        if type(value) not in (int, bool) or not -(1 << 31) <= value < (1 << 31):
            raise ValueError("LLVM closed-scalar target requires signed-i32 values")
        return value

    def emit(self, expr, env) -> str:
        return str(int(self.evaluate(expr, env)))

    def evaluate(self, expr, env):
        self._tick()
        if isinstance(expr, (IntLiteral, BoolLiteral)):
            return self._checked(expr.value)
        if isinstance(expr, Identifier):
            if expr.name == "__error__" or expr.name not in env:
                raise ValueError(f"LLVM target has unresolved identifier {expr.name!r}")
            return self._checked(env[expr.name])
        if isinstance(expr, UnaryOp):
            if (
                expr.op == TokenType.MINUS
                and isinstance(expr.operand, IntLiteral)
                and type(expr.operand.value) is int
            ):
                return self._checked(-expr.operand.value)
            value = self.evaluate(expr.operand, env)
            if expr.op == TokenType.MINUS:
                if type(value) is bool:
                    raise ValueError("LLVM unary minus does not accept Bool")
                return self._checked(-value)
            if expr.op == TokenType.NOT:
                return not value
            raise ValueError("LLVM target does not support this unary operator")
        if isinstance(expr, BinaryOp):
            left = self.evaluate(expr.left, env)
            if expr.op == TokenType.AND:
                return self.evaluate(expr.right, env) if left else left
            if expr.op == TokenType.OR:
                return left if left else self.evaluate(expr.right, env)
            right = self.evaluate(expr.right, env)
            if expr.op in {TokenType.EQEQ, TokenType.NE}:
                if (type(left) is bool) != (type(right) is bool):
                    raise ValueError(
                        "LLVM scalar equality cannot mix Bool with another type"
                    )
            elif type(left) is bool or type(right) is bool:
                raise ValueError("LLVM arithmetic and ordering do not accept Bool")
            operations = {
                TokenType.PLUS: lambda: left + right,
                TokenType.MINUS: lambda: left - right,
                TokenType.STAR: lambda: left * right,
                TokenType.PERCENT: lambda: left % right,
                TokenType.EQEQ: lambda: left == right,
                TokenType.NE: lambda: left != right,
                TokenType.LT: lambda: left < right,
                TokenType.LE: lambda: left <= right,
                TokenType.GT: lambda: left > right,
                TokenType.GE: lambda: left >= right,
            }
            if expr.op not in operations:
                raise ValueError(
                    "LLVM closed-scalar target does not support division or this operator"
                )
            try:
                return self._checked(operations[expr.op]())
            except ArithmeticError as exc:
                raise ValueError(f"LLVM constant arithmetic failed: {exc}") from exc
        if isinstance(expr, CallExpr) and isinstance(expr.callee, Identifier):
            name = expr.callee.name
            if name in env or name not in self.functions:
                raise ValueError(f"LLVM target cannot call {name!r}")
            declaration = self.functions[name]
            if len(expr.args) != len(declaration.params):
                raise ValueError("LLVM function argument count mismatch")
            values = [self.evaluate(arg, env) for arg in expr.args]
            local = dict(self.globals)
            local.update(
                zip((param[0] for param in declaration.params), values, strict=True)
            )
            self.depth += 1
            try:
                if self.depth > 32:
                    raise ValueError("LLVM compile-time call depth exceeded")
                value, returned = self.statements(
                    declaration.body.statements, local, in_function=True
                )
                if not returned:
                    raise ValueError("LLVM functions require an explicit scalar return")
                return value
            finally:
                self.depth -= 1
        raise ValueError(
            f"LLVM target does not support expression {type(expr).__name__}"
        )

    def statements(self, statements, env, *, in_function=False):
        mutable = set()
        for stmt in statements:
            self._tick()
            if isinstance(stmt, VariableDecl):
                if stmt.init_expr is None:
                    raise ValueError("LLVM target requires initialized variables")
                env[stmt.name] = self.evaluate(stmt.init_expr, env)
                if stmt.is_mut:
                    mutable.add(stmt.name)
                else:
                    mutable.discard(stmt.name)
            elif isinstance(stmt, AssignStmt) and isinstance(stmt.target, Identifier):
                if stmt.target.name not in mutable:
                    raise ValueError("LLVM assignment must target a mutable local")
                env[stmt.target.name] = self.evaluate(stmt.value, env)
            elif isinstance(stmt, ExprStmt):
                self.evaluate(stmt.expr, env)
            elif (
                isinstance(stmt, ReturnStmt) and in_function and stmt.value is not None
            ):
                return self.evaluate(stmt.value, env), True
            elif type(stmt) is FunctionDecl and not in_function:
                if stmt.name in env:
                    del env[stmt.name]
                self.functions[stmt.name] = stmt
            else:
                raise ValueError(
                    f"LLVM target does not support statement {type(stmt).__name__}"
                )
        return 0, False


def _transpile_to_llvm_ir(ast) -> str:
    """Emit a verified constant entrypoint for a closed signed-i32 program.

    This deliberately limited backend does not compile unrestricted integers,
    dynamic inputs, effects, exported functions, division, or control flow.
    The main binding becomes the process return value (subject to OS exit-code
    conventions); a program without that binding returns zero.
    """
    import dataclasses

    if getattr(ast, "parse_failed", False):
        raise ValueError("Cannot compile a malformed program")
    _validate_build_mode(ast)
    allowed = {
        IntLiteral,
        BoolLiteral,
        Identifier,
        UnaryOp,
        BinaryOp,
        CallExpr,
        VariableDecl,
        AssignStmt,
        ExprStmt,
        ReturnStmt,
        FunctionDecl,
        BlockStmt,
    }
    pending = [(stmt, 0) for stmt in ast.stmts]
    count = 0
    while pending:
        node, depth = pending.pop()
        count += 1
        if count > 1000 or depth > 64:
            raise ValueError("LLVM AST analysis budget exceeded")
        if dataclasses.is_dataclass(node):
            if type(node) not in allowed:
                raise ValueError(f"LLVM target does not support {type(node).__name__}")
            if isinstance(node, CallExpr) and node.arg_names:
                raise ValueError("LLVM target does not support named arguments")
            if isinstance(node, BinaryOp) and node.op == TokenType.SLASH:
                raise ValueError("LLVM target does not support division")
            if isinstance(node, IntLiteral) and node.value.bit_length() > 32:
                raise ValueError("LLVM target requires signed-i32 values")
            if isinstance(node, FunctionDecl):
                if isinstance(node, GeneratorDecl):
                    raise ValueError("LLVM target does not support generators")
                if node.defaults:
                    raise ValueError("LLVM target does not support parameter defaults")
                if node.effects is not None:
                    raise ValueError(
                        "LLVM target does not support function effect bounds"
                    )
                names = [p[0] for p in node.params]
                if len(names) != len(set(names)):
                    raise ValueError("LLVM target rejects duplicate parameter names")
            for field in dataclasses.fields(node):
                if field.name != "span":
                    pending.append((getattr(node, field.name), depth + 1))
        elif isinstance(node, (list, tuple)):
            if len(node) > 1000:
                raise ValueError("LLVM AST analysis budget exceeded")
            pending.extend((item, depth + 1) for item in node)
    evaluator = _LLVMExpr()
    evaluator.statements(ast.stmts, evaluator.globals)
    result = evaluator.globals.get("main", 0)
    if type(result) is not int:
        raise ValueError("LLVM entry result must be an Int")
    return "\n".join(
        [
            "; Generated by Thirsty-Lang: closed-scalar-i32/v1",
            "; All supported computation was evaluated within compile-time budgets.",
            "define i32 @main() {",
            "entry:",
            f"  ret i32 {result}",
            "}",
            "",
        ]
    )


def _build_llvm(ast, base: str, target: str, *, ir: str | None = None) -> str:
    """Write textual IR, then drive the toolchain for non-IR targets.

    ``llvm-ir`` is fully self-contained. ``llvm-asm``/``llvm-obj``/``llvm-exe``/
    ``llvm-jit`` shell out to ``llc``/``clang``/``lli``; a missing tool raises a
    clear error (the ``.ll`` is still written).
    """
    import shutil
    import subprocess

    if ir is None:
        ir = _transpile_to_llvm_ir(ast)
    ir_path = base + ".ll"
    with open(ir_path, "w", encoding="utf-8") as f:
        f.write(ir)
    if target == "llvm-ir":
        return ir_path

    exe_suffix = ".exe" if os.name == "nt" else ""
    plan = {
        "llvm-asm": ("llc", [ir_path, "-o", base + ".s"], base + ".s"),
        "llvm-obj": ("llc", ["-filetype=obj", ir_path, "-o", base + ".o"], base + ".o"),
        "llvm-exe": ("clang", [ir_path, "-o", base + exe_suffix], base + exe_suffix),
        "llvm-jit": ("lli", [ir_path], ir_path),
    }
    tool, tool_args, out_path = plan[target]
    resolved = shutil.which(tool)
    if resolved is None:
        raise RuntimeError(
            f"LLVM toolchain '{tool}' not found on PATH (required for {target}). "
            f"Textual IR was written to {ir_path}."
        )
    subprocess.run([resolved, *tool_args], check=True)
    return out_path


_PYODIDE_BOOTSTRAP = """
import hashlib
from importlib.metadata import distribution
from pathlib import Path

installed = distribution("thirsty-lang")
if installed.version != EXPECTED_VERSION:
    raise RuntimeError("Thirsty-Lang version mismatch; execution refused")
root = Path(installed.locate_file("utf")).resolve()
digest = hashlib.sha256()
for path in sorted(root.rglob("*.py")):
    relative = path.relative_to(root).as_posix().encode("utf-8")
    content = path.read_bytes()
    digest.update(len(relative).to_bytes(8, "big"))
    digest.update(relative)
    digest.update(len(content).to_bytes(8, "big"))
    digest.update(content)
if "sha256-" + digest.hexdigest() != EXPECTED_SOURCE_INTEGRITY:
    raise RuntimeError("Thirsty-Lang source fingerprint mismatch; execution refused")

from utf.thirsty_lang.lexer import Lexer
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.checker import check_ast
from utf.thirsty_lang.interpreter import Interpreter
lexer = Lexer(SRC)
parser = Parser(lexer.lex())
ast = parser.parse()
diagnostics = [*parser.errors, *check_ast(ast)]
if any(item.severity == "error" for item in diagnostics) or ast.parse_failed:
    raise RuntimeError("Thirsty-Lang source validation failed; execution refused")
with Interpreter(allow_ungoverned=ALLOW_UNGOVERNED) as interpreter:
    interpreter.interpret(ast)
"""

_PYODIDE_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Thirsty-Lang (Pyodide)</title>
</head>
<body>
<pre id="out">Loading verified runtime…</pre>
<script src="https://cdn.jsdelivr.net/pyodide/v0.26.2/full/pyodide.js"></script>
<script type="module">
const SOURCE = {source_json};
const EXPECTED_VERSION = {version_json};
const EXPECTED_SOURCE_INTEGRITY = {integrity_json};
const ALLOW_UNGOVERNED = {allow_ungoverned_json};
const BOOTSTRAP = {bootstrap_json};
async function main() {{
  const out = document.getElementById("out");
  try {{
    const pyodide = await loadPyodide();
    await pyodide.loadPackage("micropip");
    const micropip = pyodide.pyimport("micropip");
    await micropip.install("thirsty-lang==" + EXPECTED_VERSION);
    pyodide.globals.set("SRC", SOURCE);
    pyodide.globals.set("EXPECTED_VERSION", EXPECTED_VERSION);
    pyodide.globals.set("EXPECTED_SOURCE_INTEGRITY", EXPECTED_SOURCE_INTEGRITY);
    pyodide.globals.set("ALLOW_UNGOVERNED", ALLOW_UNGOVERNED);
    out.textContent = "";
    pyodide.setStdout({{batched: text => {{ out.textContent += text + "\\n"; }} }});
    await pyodide.runPythonAsync(BOOTSTRAP);
    out.textContent += "Done.";
  }} catch (error) {{
    out.textContent += "Execution failed: " + String(error);
    throw error;
  }}
}}
main();
</script>
</body>
</html>
"""


def _html_json(value) -> str:
    """JSON embedded in a script element must not contain an HTML end tag."""
    return (
        json.dumps(value, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _build_pyodide(source: str, base: str, *, allow_ungoverned: bool = False) -> str:
    """Emit a browser launcher pinned to this package version and source tree.

    The downloaded wheel must reproduce the source-only fingerprint before
    language code is imported/executed. Host Python ABI data is deliberately
    excluded: browser execution uses the separately pinned Pyodide runtime.
    """
    from utf.thirsty_lang.lexer import Lexer
    from utf.thirsty_lang.package_manager import runtime_source_integrity
    from utf.thirsty_lang.parser import Parser

    lexer = Lexer(source)
    parser = Parser(lexer.lex())
    ast = parser.parse()
    if lexer.errors or parser.errors or ast.parse_failed:
        raise ValueError("Cannot build malformed source for Pyodide")
    _validate_build_mode(ast)

    html = _PYODIDE_TEMPLATE.format(
        source_json=_html_json(source),
        version_json=_html_json(__version__),
        integrity_json=_html_json(runtime_source_integrity()),
        allow_ungoverned_json=_html_json(allow_ungoverned),
        bootstrap_json=_html_json(_PYODIDE_BOOTSTRAP),
    )
    out_path = base + ".pyodide.html"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path


def _read_optional_policy(policy_path: str | None) -> str | None:
    if policy_path is None:
        return None
    if not os.path.isfile(policy_path):
        raise FileNotFoundError(f"policy file not found: {policy_path}")
    with open(policy_path, encoding="utf-8") as f:
        return f.read()


def _emit_manifest(
    ast,
    file_path,
    source: str,
    target=None,
    governance_loss=False,
    policy_path: str | None = None,
    context_schema_path: str | None = None,
    explicit_schema: "DerivedContextSchema | None" = None,
    policy_text: str | None = None,
    guarded_js: bool = False,
    source_root: Path | None = None,
    source_modules=(),
    lock_identity: str | None = None,
    governed_stdin: bool = False,
):
    """Emit governance manifest."""
    from utf.thirsty_lang.crypto_tools import MODULE as CRYPTO_MODULE
    from utf.thirsty_lang.crypto_tools import RANDOM_TARGET_PREFIX, UUID_TARGET
    from utf.thirsty_lang.file_output import (
        MKDIR_TARGET_PREFIX,
        REMOVE_TARGET_PREFIX,
        WRITE_BYTES_TARGET_PREFIX,
        WRITE_MODULE,
        WRITE_TARGET_PREFIX,
    )
    from utf.thirsty_lang.js_input import READ_TARGETS
    from utf.thirsty_lang.js_path import PATH_MODULE, PATH_READ_TARGETS
    from utf.thirsty_lang.proof_obligations import extract_proof_obligations
    from utf.thirsty_lang.time_tools import CLOCK_TARGETS, TIME_MODULE

    if policy_text is None:
        policy_text = _read_optional_policy(policy_path)
    manifest = extract_proof_obligations(
        ast,
        source,
        file_path,
        policy_text=policy_text,
        policy_path=policy_path,
        explicit_schema_path=context_schema_path,
        explicit_schema=explicit_schema,
        target=target,
        governance_loss=governance_loss,
    )
    if guarded_js:
        if explicit_schema is not None:
            manifest["build"]["context_schema"] = {
                "mode": "explicit",
                "fingerprint": ContextSchema.from_dict(
                    explicit_schema.to_dict()
                ).fingerprint(),
            }
        if lock_identity is not None:
            manifest["build"]["project_lock"] = {"integrity": lock_identity}
        programs = (
            (item.program for item in source_modules) if source_modules else (ast,)
        )
        from utf.thirsty_lang.package_catalog import is_source_import

        modules = {
            stmt.module_path
            for program in programs
            for stmt in program.stmts
            if isinstance(stmt, ImportStmt) and not is_source_import(stmt.module_path)
        }
        dependencies = {module.path: module for module in source_modules[1:]}
        targets = set(modules)
        if dependencies:
            if source_root is None:
                raise ValueError("Dependency manifest requires a source root")
            targets.update(
                str(source_root.joinpath(*module.parts))
                for module in dependencies.values()
            )
            manifest["build"]["source_dependencies"] = [
                {"path": path, "sha256": dependencies[path].digest}
                for path in sorted(dependencies)
            ]
        manifest["build"].update(
            artifact_governance_required=True,
            host_policy_configuration_preserved=True,
            host="node-tarl/v1",
            authority="host-asserted-subject",
            supported_effects=[
                *({"action": "import", "target": target} for target in sorted(targets)),
                *(
                    {"action": "read", "target_prefix": prefix}
                    for module, prefix in dict.fromkeys(READ_TARGETS.values())
                    if module in modules
                ),
                *(
                    {"action": "read", "target": target}
                    for target in CLOCK_TARGETS.values()
                    if TIME_MODULE in modules
                ),
                *(
                    [
                        {"action": "read", "target_prefix": RANDOM_TARGET_PREFIX},
                        {"action": "read", "target": UUID_TARGET},
                    ]
                    if CRYPTO_MODULE in modules
                    else []
                ),
                *(
                    {"action": "read", **target}
                    for base in PATH_READ_TARGETS
                    for target in ({"target": base}, {"target_prefix": base + ":"})
                    if PATH_MODULE in modules
                ),
                *(
                    {"action": "write", "target_prefix": prefix}
                    for prefix in (
                        WRITE_TARGET_PREFIX,
                        WRITE_BYTES_TARGET_PREFIX,
                        MKDIR_TARGET_PREFIX,
                        REMOVE_TARGET_PREFIX,
                    )
                    if WRITE_MODULE in modules
                ),
                *([{"action": "read", "target": "stdin"}] if governed_stdin else []),
                *(
                    [{"action": "network", "target_prefix": dns_tools.TARGET_PREFIX}]
                    if async_dns.MODULE in modules
                    else []
                ),
                *(
                    [
                        {"action": "network", "target_prefix": https_tools.TARGET_PREFIX},
                        {"action": "network", "target_prefix": https_tools.POST_TARGET_PREFIX},
                    ]
                    if async_https.MODULE in modules
                    else []
                ),
                *(
                    [{"action": "network", "target_prefix": https_stream.TARGET_PREFIX}]
                    if https_stream.MODULE in modules
                    else []
                ),
                {"action": "write", "target": "stdout"},
            ],
            implicit_main_output=False,
            main_output_requires_stdout_permission=False,
        )
        block = module_shield(ast)
        if block is not None:
            from utf.thirsty_lang.shield import release_target, stdout_grant

            body = checked_body(block)
            site = block.span[:2]
            grants = sorted(
                {
                    stdout_grant(source, site, public_record(stmt))
                    for stmt in body.statements
                    if isinstance(stmt, PourStmt)
                }
            )
            manifest["build"].update(
                host="node-shield/v1",
                authority="signed-expiring-subject",
                supported_effects=(
                    [{"action": "write", "target": "stdout"}] if grants else []
                ),
                shield={
                    "site": list(site),
                    "grants": grants,
                    "max_publications_per_run": 1,
                },
            )
            if body.releases:
                selectors = sorted(set(body.releases.values()))
                manifest["build"]["shield"]["releases"] = [
                    {"input": binding, "recipient": recipient}
                    for binding, recipient in selectors
                ]
                manifest["build"]["supported_effects"].extend(
                    {"action": "release", "target": release_target(recipient)}
                    for recipient in sorted({recipient for _, recipient in selectors})
                )
            if body.reports:
                profiles = sorted(
                    set(body.reports.values()), key=lambda item: item.wire_payload()
                )
                manifest["build"]["shield"]["reports"] = [
                    item.to_dict() for item in profiles
                ]
                manifest["build"]["supported_effects"].extend(
                    {"action": "report", "target": target}
                    for target in sorted({item.target for item in profiles})
                )
            if body.file_reads:
                manifest["build"]["shield"]["file_reads"] = list(
                    body.file_reads.values()
                )
                manifest["build"]["supported_effects"].append(
                    {"action": "read", "target_prefix": "thirst::fs.read_file:"}
                )
            if body.file_releases:
                routes = sorted(set(body.file_releases.values()))
                manifest["build"]["shield"]["file_releases"] = [
                    {"file": name, "recipient": recipient} for name, recipient in routes
                ]
                declared_recipients = {
                    recipient for _, recipient in body.releases.values()
                }
                manifest["build"]["supported_effects"].extend(
                    {"action": "release", "target": release_target(recipient)}
                    for recipient in sorted(
                        {recipient for _, recipient in routes} - declared_recipients
                    )
                )
    # Backward-compatible policy envelope retained for existing consumers.
    manifest["governance_policy"] = {
        "tarl": {
            "path": policy_path,
            "hash": manifest["policy_dependencies"]["hash"],
        },
        "shadow_thirst": manifest["shadow_convergence_result"],
    }
    manifest_path = os.path.splitext(file_path)[0] + ".manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"Manifest: {manifest_path}")


def _proof_report(args, require_policy: bool) -> tuple[dict, list]:
    from utf.thirsty_lang.checker import check_ast
    from utf.thirsty_lang.lexer import Lexer
    from utf.thirsty_lang.parser import Parser
    from utf.thirsty_lang.proof_obligations import extract_proof_obligations

    if not os.path.isfile(args.file):
        print(f"Error: File not found: {args.file}", file=sys.stderr)
        sys.exit(1)
    policy_path = getattr(args, "policy", None)
    if require_policy and not policy_path:
        print("Error: --policy is required", file=sys.stderr)
        sys.exit(1)
    policy_text = _read_optional_policy(policy_path)
    source = read_source_text(args.file)
    lexer = Lexer(source)
    parser = Parser(lexer.lex())
    ast = parser.parse()
    diagnostics = []
    diagnostics.extend(lexer.errors)
    diagnostics.extend(parser.errors)
    diagnostics.extend(check_ast(ast, effect_warnings=True))
    report = extract_proof_obligations(
        ast,
        source,
        args.file,
        policy_text=policy_text,
        policy_path=policy_path,
        explicit_schema_path=getattr(args, "context_schema", None),
        diagnostics=diagnostics,
    )
    return report, diagnostics


def cmd_prove(args):
    """Emit a proof-obligation report without executing side effects."""
    report, diagnostics = _proof_report(args, require_policy=True)
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.emit_manifest:
        manifest_path = os.path.splitext(args.file)[0] + ".proof-obligations.json"
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, sort_keys=True)
    has_errors = any(d.severity == "error" for d in diagnostics)
    schema = report.get("context_schema") or {}
    schema_failed = schema.get("status") not in {"complete", "explicit"}
    if has_errors or schema_failed:
        sys.exit(1)


def cmd_explain_denial(args):
    """Explain missing policy/context/authority/proof conditions."""
    from utf.thirsty_lang.proof_obligations import denial_explanation

    report, _diagnostics = _proof_report(args, require_policy=False)
    explanation = denial_explanation(report)
    print(json.dumps(explanation, indent=2, sort_keys=True))


def cmd_govern(args):
    """Governance operations."""

    if not args.file:
        # Scan for .thirsty files
        import glob

        files = glob.glob("**/*.thirsty", recursive=True)
        if not files:
            print("No .thirsty files found.", file=sys.stderr)
            sys.exit(1)
        args.file = files[0]

    ast, errors, source = _lex_parse_check(args.file)

    if args.report:
        print(f"Governance Report for: {args.file}")
        mode, governance_required = resolve_execution_mode(
            ast.header.mode if ast.header else None
        )
        print(f"  Mode: {mode}")
        print(f"  Governance: {'required' if governance_required else 'disabled'}")
        print(
            f"  Functions: {sum(1 for s in ast.stmts if hasattr(s, 'name') and hasattr(s, 'params'))}"
        )
        print(f"  Errors: {len(errors)}")
        for e in errors:
            print(f"    [{e.code}] {e.message}")

    if args.auto_tarl:
        # Auto-generate T.A.R.L. policy
        tarl_policy = "# Auto-generated T.A.R.L. Policy\n"
        for stmt in ast.stmts:
            if hasattr(stmt, "name") and getattr(stmt, "name", None):
                tarl_policy += f'\nwhen action == "{stmt.name}" => ALLOW\n'
        tarl_policy += "\nwhen true => DENY  # Default deny\n"

        # Evaluate policy against each function via TarlRuntime
        from utf.tarl.core import PolicyParser, evaluate_policy
        from utf.tarl.runtime import TarlRuntime

        policy = PolicyParser.parse(tarl_policy, name="auto-tarl")
        TarlRuntime(policy=policy)
        verdicts = []

        for stmt in ast.stmts:
            if hasattr(stmt, "name") and hasattr(stmt, "params"):
                context = {
                    "action": stmt.name,
                    "params": len(getattr(stmt, "params", [])),
                    "body_len": (
                        len(stmt.body.stmts) if hasattr(stmt.body, "stmts") else 0
                    ),
                }
                decision = evaluate_policy(context, policy_text=tarl_policy)
                verdicts.append(
                    (
                        stmt.name,
                        (
                            decision.verdict.value
                            if hasattr(decision, "verdict")
                            else str(decision)
                        ),
                    )
                )
                print(
                    f"  [{decision.verdict.value if hasattr(decision, 'verdict') else decision}] {stmt.name}"
                )

        # Write policy file
        tarl_path = os.path.splitext(args.file)[0] + ".tarl"
        with open(tarl_path, "w", encoding="utf-8") as f:
            f.write(tarl_policy)
        print(f"T.A.R.L. policy: {tarl_path}")

        if args.enforce:
            denied = [name for name, v in verdicts if v == "DENY"]
            if denied:
                print(
                    f"Enforce failed: {len(denied)} function(s) denied: {' '.join(denied)}",
                    file=sys.stderr,
                )
                sys.exit(1)


def cmd_add(args):
    """Add a dependency."""
    from utf.thirsty_lang.package_manager import PackageManager

    pm = PackageManager()
    pm.parse_manifest()

    if "@" in args.package:
        name, version = args.package.split("@", 1)
    else:
        name = args.package
        version = "*"

    pm.add_dependency(name, version)
    pm.generate_lock()
    pm.write_lock()
    print(f"Added: {name}@{version}")


def cmd_audit(args):
    """Audit dependencies."""
    from utf.thirsty_lang.package_manager import PackageManager

    pm = PackageManager()
    issues = pm.audit_dependencies()

    if not issues:
        print("No dependency issues found.")
        return

    for issue in issues:
        print(f"  [{issue['type']}] {issue['message']}")

    if args.fix:
        pm.generate_lock()
        if not pm.write_lock():
            raise OSError("Could not write the regenerated lockfile")
        print("Lockfile regenerated.")
    else:
        sys.exit(1)


def cmd_lock(args):
    """Generate or update lockfile."""
    from utf.thirsty_lang.package_manager import PackageManager

    pm = PackageManager()
    pm.parse_manifest()
    pm.generate_lock()
    if not pm.write_lock():
        raise OSError("Could not write thirsty.lock")
    print("Lockfile generated: thirsty.lock")


def cmd_package_sign(args):
    """Print the catalog field for an offline package release signature."""
    from utf.thirsty_lang.package_catalog import sign_package_release

    signature = sign_package_release(
        args.catalog, args.name, args.version, args.key_file
    )
    print(f'signature = "{signature}"')


def cmd_package_fetch(args):
    """Fetch source bytes for the consumer's signed package catalog."""
    from utf.thirsty_lang.package_fetch import fetch_packages

    count = fetch_packages(Path.cwd(), args.origin, args.ca_file)
    print(f"Fetched {count} package source file{'s' if count != 1 else ''}.")


def cmd_doctor(args):
    """Project health check."""
    checks_passed = 0
    checks_failed = 0

    print("Thirsty-Lang Doctor — Project Health Check")
    print()

    # Check thirsty.toml
    if os.path.exists("thirsty.toml"):
        print("✓ thirsty.toml found")
        checks_passed += 1
    else:
        print("✗ thirsty.toml missing")
        checks_failed += 1

    # Check thirsty.lock
    if os.path.exists("thirsty.lock"):
        print("✓ thirsty.lock found")
        checks_passed += 1
    else:
        print("✗ thirsty.lock missing")
        checks_failed += 1

    # Check source dir
    if os.path.isdir("src"):
        thirsty_files = []
        for root, _dirs, files in os.walk("src"):
            for f in files:
                if f.endswith(".thirsty"):
                    thirsty_files.append(os.path.join(root, f))
        if thirsty_files:
            print(f"✓ {len(thirsty_files)} .thirsty source files found")
            checks_passed += 1
        else:
            print("✗ No .thirsty files in src/")
            checks_failed += 1
    else:
        print("✗ src/ directory missing")
        checks_failed += 1

    # Check Python environment
    print(
        f"✓ Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    checks_passed += 1

    # Summary
    print()
    print(f"Passed: {checks_passed}, Failed: {checks_failed}")

    if args.fix and checks_failed > 0:
        from utf.thirsty_lang.package_manager import (
            create_thirsty_lock,
            create_thirsty_toml,
        )

        if not os.path.exists("thirsty.toml"):
            create_thirsty_toml(".", "my-project")
            print("Created thirsty.toml")
        if not os.path.exists("thirsty.lock"):
            create_thirsty_lock(".")
            print("Created thirsty.lock")
        if not os.path.isdir("src"):
            os.makedirs("src")
            print("Created src/ directory")

    if checks_failed > 0:
        sys.exit(1)


def cmd_lsp(args):
    """Start the selected language server."""
    if getattr(args, "language", "tarl") == "thirsty":
        if args.port is not None:
            raise ValueError("The Thirsty source language server uses stdio")
        from utf.thirsty_lang.lsp import run_stdio

        status = run_stdio()
        if status:
            sys.exit(status)
        return

    from utf.tarl.lsp import TarlLanguageServer

    if args.stdio:
        TarlLanguageServer().run()
    else:
        _serve_lsp_socket(9898 if args.port is None else args.port)


def _serve_lsp_socket(port, host="127.0.0.1"):
    """Serve one LSP session over a TCP socket using the JSON-RPC server."""
    import socket

    from utf.tarl.lsp import TarlLanguageServer

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind((host, port))
        server.listen(1)
        print(f"LSP server listening on {host}:{port}")
        conn, addr = server.accept()
        print(f"Connection from {addr}")
        try:
            rstream = conn.makefile("rb")
            wstream = conn.makefile("wb")
            TarlLanguageServer(stdin=rstream, stdout=wstream).run()
        finally:
            conn.close()
    finally:
        server.close()


def cmd_docs(args):
    """Generate documentation."""

    output_dir = args.output_dir
    os.makedirs(output_dir, exist_ok=True)

    # Generate simple HTML docs
    html = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Thirsty-Lang Documentation</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; background: #0a0e27; color: #e0e0e0; }
        h1, h2, h3 { color: #00d4aa; }
        code { background: #1a1f3a; padding: 2px 6px; border-radius: 3px; color: #ff79c6; }
        pre { background: #1a1f3a; padding: 16px; border-radius: 8px; overflow-x: auto; border: 1px solid #2a2f5a; }
        .keyword { color: #ff79c6; }
        .string { color: #f1fa8c; }
        .comment { color: #6272a4; }
        .type { color: #8be9fd; }
        nav { position: fixed; left: 20px; top: 20px; width: 200px; }
        nav a { display: block; color: #00d4aa; text-decoration: none; padding: 4px 0; }
        nav a:hover { color: #ff79c6; }
        @media (max-width: 1200px) { nav { position: static; width: 100%; } }
    </style>
</head>
<body>
    <h1>🌊 Thirsty-Lang Documentation</h1>
     <p>Version __VERSION__: a governance-first language family with
     proof-carrying T.A.R.L. policy decisions.</p>
     <p><a href="https://github.com/IAmSoThirsty/Thirsty-lang/blob/master/docs/THIRSTY_LANG_UTF_101.md">Canonical Thirsty-Lang UTF 101 manual</a></p>

    <h2>Quick Start</h2>
    <pre><code><span class="keyword">module</span> hello: governed

<span class="keyword">glass</span> <span class="type">greet</span>(name: String) {
    <span class="keyword">return</span> <span class="string">"hello, "</span> + name + <span class="string">"!"</span>
}

<span class="keyword">drink</span> main = greet(<span class="string">"thirsty world"</span>)
main</code></pre>

    <h2>Keywords</h2>
    <p>Core: drink, pour, sip, thirsty, hydrated, thirst, quench, refill, glass, reservoir, well, of, flood, drip, evaporate, condense, fountain, return, mut, empty</p>
    <p>Security: shield, sanitize, armor, morph, detect, defend</p>
     <p>Structured flow: cascade, spillage, cleanup, throw</p>
     <p>T.A.R.L. policy files: policy, when, ALLOW, DENY, ESCALATE</p>
    <p>Shadow Thirst: mutation, validated_canonical, shadow, invariant, canonical, promote, reject</p>

    <h2>Types</h2>
     <p>Int, Float, Bool, String, Bytes, Void, Any, Error, Quenched, Reservoir, Task, Result, Governed</p>

    <h2>CLI</h2>
    <p><code>thirsty run file.thirsty</code> — Execute a program</p>
    <p><code>thirsty repl</code> — Interactive REPL</p>
     <p><code>thirsty fmt file.thirsty</code> — Format source</p>
     <p><code>thirsty new project</code> — Scaffold project</p>
     <p>Installed companion commands: <code>tarl</code>, <code>tarl-lsp</code>,
     <code>thirst-of-gods</code>, <code>shadow-thirst</code>, <code>tscg</code>,
     and <code>tscg-b</code>.</p>

    <footer>
         <p>Thirsty-Lang v__VERSION__ — The Universal Thirsty Family</p>
    </footer>
</body>
 </html>""".replace("__VERSION__", __version__)

    index_path = os.path.join(output_dir, "index.html")
    with open(index_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Documentation: {index_path}")


if __name__ == "__main__":
    main()

"""Canonical stdout and import checks for the governed JavaScript host.

The host sends a UTF-8 JSON request for every check. A bind validates the policy
and asserted subject, check-write requests permission, and write requests it
again immediately before publishing UTF-8 bytes to stdout. JSON operations
send their results over a pipe read by the verified Node host. Verified stdout
sessions publish directly on inherited stdout and acknowledge on descriptor 3.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from time import monotonic_ns
from typing import BinaryIO, TextIO

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.broker import CapabilityBroker, CapabilityDenied
from utf.tarl.context import load_context_json, prepare_context
from utf.tarl.core import PolicyParser, SafeExpr, _strip_policy_comment
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.runtime import TarlRuntime
from utf.tarl.schema import ContextSchema
from utf.tarl.spec import TarlPolicy, TarlVerdict
from utf.tarl.verifier import positive_context_authority_admissible
from utf.thirsty_lang import (
    async_dns,
    async_https,
    casing_tools,
    csv_codec,
    dns_tools,
    grapheme_tools,
    https_stream,
    https_tools,
    js_log,
    task_operations,
    timezone_tools,
    toml_codec,
    url_tools,
)
from utf.thirsty_lang._casing_data import UNICODE_VERSION as CASING_VERSION
from utf.thirsty_lang._grapheme_data import UNICODE_VERSION
from utf.thirsty_lang._timezone_data import TZDB_SHA256, TZDB_VERSION
from utf.thirsty_lang.crypto_tools import MODULE as CRYPTO_MODULE
from utf.thirsty_lang.crypto_tools import (
    RANDOM_TARGET_PREFIX,
    UUID_TARGET,
    checked_random_size,
)
from utf.thirsty_lang.effect_bounds import EffectBound, checked_effects
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.file_output import (
    MKDIR_TARGET_PREFIX,
    REMOVE_TARGET_PREFIX,
    WRITE_BYTES_TARGET_PREFIX,
    WRITE_MODULE,
    WRITE_TARGET_PREFIX,
    create_canonical_directories,
    missing_directories,
    output_parts,
    remove_canonical_entry,
    write_bytes_atomic,
    write_file_atomic,
)
from utf.thirsty_lang.governed_values import governed_call_context
from utf.thirsty_lang.js_broker_transport import serve_session
from utf.thirsty_lang.js_crypto import COMPUTE as CRYPTO_COMPUTE
from utf.thirsty_lang.js_crypto import ENTROPY_OPS, RANDOM_BYTES, UUID4, crypto_response
from utf.thirsty_lang.js_governed import MAX_CALL_FIELDS, decode_governed_snapshot
from utf.thirsty_lang.js_input import (
    CHECK_FILE_LINES,
    READ_FILE_CHUNK,
    READ_FILE_LINE_CHUNK,
    READ_TARGETS,
    canonical_exists,
    decode_file_chunk_offset,
    decode_file_hex,
    environment_key,
    file_chunk_limit,
    file_parts,
    list_canonical_directory,
    read_file_bytes,
    read_file_chunk,
    read_limit,
    text_input,
)
from utf.thirsty_lang.js_path import (
    PATH_LEXICAL,
    PATH_MODULE,
    PATH_OPERATIONS,
    PATH_READS,
    path_arguments,
    path_read_target,
    path_response,
)
from utf.thirsty_lang.js_sqlite_snapshot import OPERATION as SQLITE_SNAPSHOT_OPERATION
from utf.thirsty_lang.js_sqlite_snapshot import snapshot_response
from utf.thirsty_lang.js_stdlib import (
    GUEST_OPERATION_FAILED,
    JSON_WIRE_LIMIT,
    NODE_MODULES,
    SEQUENCE_STOP_STATUS,
    GuestOperationError,
    configuration_response,
    json_response,
    json_value_reply,
)
from utf.thirsty_lang.json_schema import JSON_MAX_RESULT_UNITS
from utf.thirsty_lang.lexer import is_identifier_spelling
from utf.thirsty_lang.network_budget import (
    NETWORK_INPUT_ENV,
    NETWORK_OPERATIONS_ENV,
    NetworkBudget,
    NetworkBudgetExceeded,
)
from utf.thirsty_lang.node_file_output import (
    BUDGET_ENV,
    FILE_INPUT_STOP_STATUS,
    FILE_OUTPUT_STOP_STATUS,
    NodeFileInputBudgetError,
    NodeFileInputBudgetExceeded,
    NodeFileOutputBudgetError,
    NodeFileOutputBudgetExceeded,
    read_node_file_input,
    reserve_file_output,
)
from utf.thirsty_lang.proof_obligations import derive_context_schema
from utf.thirsty_lang.sqlite_snapshot import MODULE as SQLITE_MODULE
from utf.thirsty_lang.stdout_audit import (
    PublicationDispatch,
    PublicationIntentDenied,
    PublicationOutcomeUnavailable,
    require_unprotected_audit_destination,
)
from utf.thirsty_lang.task_scope import (
    MAX_PENDING_TASKS,
    TaskCancelled,
    TaskScope,
    checked_wait_ms,
)
from utf.thirsty_lang.text_tools import (
    MAX_PARTS,
    MAX_TEXT_BYTES,
    TEXT_MODULE,
    normalize,
)
from utf.thirsty_lang.time_tools import CLOCK_TARGETS, TIME_MODULE, epoch_ms, now

_FIELDS = {
    "action": "string",
    "target": "string",
    "authority": "string",
    "authority_subject": "string",
    "authority_authenticated": "bool",
    "authority_grants": "list",
}
_STATIC_FUNCTIONS = {
    "IS_TRUE",
    "VALUE_OR",
    "LOWER",
    "UPPER",
    "LEN",
    "CONTAINS",
    "STARTS_WITH",
    "ENDS_WITH",
    "MATCHES",
}
_CSV_OPERATIONS = {"csv-parse": csv_codec.parse, "csv-stringify": csv_codec.stringify}
_GRAPHEME_OPERATIONS: dict[str, Callable[..., object]] = {
    grapheme_tools.SPLIT_OP: grapheme_tools.split,
    grapheme_tools.COUNT_OP: grapheme_tools.count,
    grapheme_tools.SLICE_OP: grapheme_tools.slice_offsets,
}
_CASING_OPERATIONS = {
    casing_tools.LOWER_OP: casing_tools.lower,
    casing_tools.UPPER_OP: casing_tools.upper,
}
_UNICODE_RESULTS = {
    "normalize-text",
    *_CASING_OPERATIONS,
    grapheme_tools.SPLIT_OP,
    grapheme_tools.SLICE_OP,
}
_TZ_INSTANT_OPERATIONS: dict[str, Callable[[int, str], str | int]] = {
    timezone_tools.FORMAT_OP: timezone_tools.format_local,
    timezone_tools.OFFSET_OP: timezone_tools.offset_seconds,
}
_TZ_OPERATIONS = {*_TZ_INSTANT_OPERATIONS, timezone_tools.RESOLVE_OP}
_URL_OPERATIONS: dict[str, Callable[[object], object]] = {
    url_tools.PARSE_OP: url_tools.parse_http,
    url_tools.ENCODE_OP: url_tools.encode_component,
    url_tools.DECODE_OP: url_tools.decode_component,
}
_TOML_OPERATIONS = frozenset({"toml-parse", "toml-dump"})
_YAML_OPERATIONS = frozenset({"yaml-parse", "yaml-dump"})
_CONFIG_OPERATIONS = _TOML_OPERATIONS | _YAML_OPERATIONS
_JSON_OPERATIONS = frozenset({"json-parse", "json-parse-checked", "json-stringify"})
_DATA_IMPORTS = {
    **dict.fromkeys(_URL_OPERATIONS, url_tools.MODULE),
    **dict.fromkeys(_TZ_OPERATIONS, timezone_tools.MODULE),
    **dict.fromkeys(_CASING_OPERATIONS, casing_tools.MODULE),
    **dict.fromkeys(_GRAPHEME_OPERATIONS, grapheme_tools.MODULE),
    CRYPTO_COMPUTE: CRYPTO_MODULE,
    **dict.fromkeys(_JSON_OPERATIONS, "thirst::json"),
    **dict.fromkeys(_TOML_OPERATIONS, toml_codec.MODULE),
    **dict.fromkeys(_YAML_OPERATIONS, "thirst::yaml"),
    "normalize-text": TEXT_MODULE,
    SQLITE_SNAPSHOT_OPERATION: SQLITE_MODULE,
    **dict.fromkeys(_CSV_OPERATIONS, csv_codec.MODULE),
    **dict.fromkeys(PATH_LEXICAL, PATH_MODULE),
}
_CHUNK_READS = {READ_FILE_CHUNK, READ_FILE_LINE_CHUNK}
_FILE_READS = {"read-file", "read-bytes", *_CHUNK_READS}
_FILE_WRITES = {
    "write-file": WRITE_TARGET_PREFIX,
    "write-bytes": WRITE_BYTES_TARGET_PREFIX,
    "make-directory": MKDIR_TARGET_PREFIX,
    "remove-entry": REMOVE_TARGET_PREFIX,
}
_PRIVATE_OPS = (
    *_DATA_IMPORTS,
    *ENTROPY_OPS,
    *READ_TARGETS,
    *CLOCK_TARGETS,
    *PATH_READS,
    *_FILE_WRITES,
    "governed-call",
    "validate-governed-context",
    dns_tools.LOOKUP_OP,
    *async_dns.OPS,
    *async_https.OPS,
    task_operations.READY_OP,
    task_operations.WAIT_ANY_OP,
    task_operations.WAIT_ALL_OP,
    https_tools.GET_OP,
    https_tools.POST_OP,
    *https_stream.OPS,
)


_NETWORK_DISPATCH_OPS = {
    dns_tools.LOOKUP_OP, async_dns.BEGIN_OP, https_tools.GET_OP, https_tools.POST_OP,
    *async_https.BEGIN_OPS, https_stream.OPEN_OP,
}
_NETWORK_METERED_OPS = _NETWORK_DISPATCH_OPS | {
    async_dns.JOIN_OP, async_https.JOIN_OP, https_stream.PULL_OP,
}
_TASK_MODULES = {async_dns.TASK_TAG: async_dns, async_https.TASK_TAG: async_https}


@dataclass(frozen=True, slots=True)
class _TaskObservation:
    handle: tuple[object, str]
    module: str
    target: str
    effects: EffectBound | None


def _task_observations(
    scope: TaskScope, value: object, authority: str,
) -> tuple[_TaskObservation, ...]:
    if type(value) is not list or not 1 <= len(value) <= MAX_PENDING_TASKS:
        raise ValueError(f"Expected one to {MAX_PENDING_TASKS} Tasks")
    observations: list[_TaskObservation] = []
    seen: set[str] = set()
    for entry in value:
        if type(entry) is not dict or set(entry) != {"ticket", "kind", "effects"}:
            raise ValueError("Invalid task wait entry")
        kind, ticket = entry["kind"], entry["ticket"]
        if type(kind) is not str or kind not in _TASK_MODULES or type(ticket) is not str:
            raise ValueError("Invalid task wait handle")
        if ticket in seen:
            raise ValueError("Task wait requires distinct handles")
        seen.add(ticket)
        task_module = _TASK_MODULES[kind]
        target = scope.target(task_module.KIND, ticket, subject=authority)
        observations.append(_TaskObservation(
            (task_module.KIND, ticket), task_module.MODULE, target, checked_effects(entry["effects"]),
        ))
    return tuple(observations)


class _OutputDeadline(TimeoutError):
    """Execution expired before a filesystem change could occur."""


class _DataDeadline(TimeoutError):
    """Execution expired within an admitted data adapter."""


class _DelimitedExpression(SafeExpr):
    """Use TARL's expression grammar and require comma-separated arguments."""

    def _arguments(self, closing, parse_item):
        arguments = []
        if self.current().type != closing:
            arguments.append(parse_item())
            while self.current().type == "COMMA":
                self.advance()
                arguments.append(parse_item())
        self.expect(closing)
        return arguments

    def _parse_inline_set(self):
        self.expect("LBRACKET")
        return ("set", self._arguments("RBRACKET", self.parse_primary))

    def _parse_function_body(self, name):
        if name.upper() in {"IS_TRUE", "VALUE_OR"}:
            return super()._parse_function_body(name)
        arguments = self._arguments("RPAREN", self.parse_expr)
        arity = 1 if name.upper() in {"LOWER", "UPPER", "LEN"} else 2
        if len(arguments) != arity:
            raise ValueError(f"{name} requires {arity} argument(s)")
        return ("call", name.upper(), arguments)


def _condition_key(condition: str, call_fields: frozenset[str]) -> str:
    tokens = PolicyParser._tokenize(condition)
    for index, token in enumerate(tokens):
        if token.type == "STRING" and token.pos > len(condition):
            raise ValueError("unterminated policy string")
        if token.type == "SOURCE" or (token.type == "DOT" and not call_fields):
            raise ValueError("the stdout adapter has no external or nested context")
        if token.type == "IDENT":
            if tokens[index + 1].type == "LPAREN":
                if token.value.upper() not in _STATIC_FUNCTIONS:
                    raise ValueError(f"unsupported policy function {token.value}")
            elif (
                (index == 0 or tokens[index - 1].type != "DOT")
                and token.value not in _FIELDS
                and token.value not in call_fields
            ):
                raise ValueError(f"unknown stdout policy field {token.value}")
    parser = _DelimitedExpression(tokens)
    tree = parser.parse_expr()
    parser.expect("EOF")
    return repr(tree)


def parse_js_policy(
    policy_text: str,
    *,
    call_fields: frozenset[str] = frozenset(),
    context_schema: ContextSchema | None = None,
) -> TarlPolicy:
    if type(policy_text) is not str:
        raise ValueError("a TARL policy string is required")
    # Proofs bind the UTF-8 policy source. JSON can also encode lone surrogates.
    policy_text.encode("utf-8")
    conditions: set[str] = set()
    named = False
    for number, raw in enumerate(policy_text.split("\n"), 1):
        line = _strip_policy_comment(raw).strip()
        if not line:
            continue
        header = PolicyParser.POLICY_HEADER_RE.fullmatch(line)
        if header and not header.group(2) and not header.group(4):
            if named or conditions:
                raise ValueError(
                    f"line {number}: only one optional leading policy header is supported"
                )
            named = True
            continue
        rule = PolicyParser.RULE_RE.fullmatch(line)
        if rule is None or rule.group(3) is not None:
            raise ValueError(f"line {number}: expected a static TARL rule")
        try:
            key = _condition_key(rule.group(1).strip(), call_fields)
        except (SafeExpr.ParseError, ValueError, RecursionError) as error:
            raise ValueError(
                f"line {number}: invalid stdout policy condition: {error}"
            ) from error
        if key in conditions:
            raise ValueError(f"line {number}: duplicate policy condition")
        conditions.add(key)
    if not conditions:
        raise ValueError("at least one static TARL rule is required")

    policy = PolicyParser.parse(policy_text)
    if context_schema is not None:
        context_schema.fingerprint()
    schema = derive_context_schema(policy_text)
    if not schema.complete and context_schema is None:
        raise ValueError(
            "the stdout policy requires a completely derived context schema"
        )
    for field in schema.fields:
        name = field["name"]
        if name in _FIELDS:
            if _FIELDS[name] not in field["kinds"]:
                raise ValueError(f"unsupported stdout policy type for {name}")
        elif name.split(".", 1)[0] not in call_fields:
            raise ValueError(f"unsupported stdout policy field {name}")
    return policy


def validate_js_policy(
    policy_text: str,
    *,
    call_fields: frozenset[str] = frozenset(),
    context_schema: ContextSchema | None = None,
) -> None:
    """Validate the single-policy, fixed-context profile used by the Node host."""
    parse_js_policy(policy_text, call_fields=call_fields, context_schema=context_schema)


def _https_reply(response: dict[str, int | bytes]) -> bytes:
    status, body = response["status"], response["body"]
    assert isinstance(status, int) and isinstance(body, bytes)
    return json.dumps([status, body.hex()]).encode("ascii")


@contextmanager
def _result_allowance(limit: int | None) -> Iterator[None]:
    """Enforce the verified host's remaining allowance before serializing a reply."""
    if limit is None:
        # Count-only requests and older private envelopes carry no output cap.
        yield
        return
    limits = ExecutionLimits(max_total_sequence_units=limit)
    with closing(ExecutionDomain(limits)) as domain, domain.enter():
        yield


def _bounded_data_reply(
    limit: int | None, operation: Callable[..., object], *args: object
) -> bytes:
    with _result_allowance(limit):
        value = operation(*args)
    return json.dumps(value, ensure_ascii=True).encode("ascii")


def _serve(
    stdin: BinaryIO,
    stdout: BinaryIO,
    stderr: TextIO,
    *,
    private_json: bool = False,
    private_session: bool = False,
    stdout_session: bool = False,
    tasks: TaskScope | None = None,
    streams: https_stream.HttpsStreamScope | None = None,
    network_budget: NetworkBudget | None = None,
) -> int:
    deadline = int(os.environ.get("THIRSTY_JS_DEADLINE_NS", "0"))

    def expired() -> bool:
        if deadline and monotonic_ns() >= deadline:
            print("execution stopped: Node deadline exceeded", file=stderr)
            return True
        return False

    def data_checkpoint() -> None:
        if expired():
            raise _DataDeadline

    if expired():
        return 124
    try:
        raw = stdin.read(JSON_WIRE_LIMIT + 1) if private_json else stdin.read()
        if private_json and len(raw) > JSON_WIRE_LIMIT:
            raise ValueError("JSON request exceeds the Node transport limit")
        request = load_context_json(raw.decode("utf-8"))
        if type(request) is not dict:
            raise ValueError("expected an object")
        op = request.get("op")
        if type(op) is not str:
            raise ValueError("expected an operation name")
        if stdout_session and (
            private_json or private_session or op not in ("check-write", "write")
        ):
            raise ValueError("Unexpected stdout session operation")
        keys = {"op", "policy", "authority"}
        context_schema = None
        schema_hash = os.environ.get("THIRSTY_JS_CONTEXT_SCHEMA_HASH")
        if schema_hash is not None:
            keys.add("context_schema")
            raw_schema = request.get("context_schema")
            if type(raw_schema) is not dict:
                raise ValueError("Context schema required by the verified Node launch")
            context_schema = ContextSchema.from_dict(raw_schema)
            if context_schema.fingerprint() != schema_hash:
                raise ValueError(
                    "Context schema does not match the verified Node launch"
                )
        call_fields: frozenset[str] = frozenset()
        if "call_fields" in request:
            keys.add("call_fields")
            fields = request["call_fields"]
            if (
                type(fields) is not list
                or len(fields) > MAX_CALL_FIELDS
                or any(not is_identifier_spelling(name) for name in fields)
            ):
                raise ValueError("Invalid governed function parameter inventory")
            call_fields = frozenset(fields)
            if len(fields) != len(call_fields) or "result" in call_fields:
                raise ValueError("Invalid governed function parameter inventory")
        bound = None
        if "effects" in request:
            keys.add("effects")
            if type(request["effects"]) is not list:
                raise ValueError("expected an effect bound array")
            bound = checked_effects(request["effects"])
        record_field = None
        for field in ("log", "report"):
            if field not in request:
                continue
            if (
                record_field
                or op not in ("check-write", "write")
                or private_json
                or private_session
            ):
                raise ValueError("Expected a single direct output record")
            record_field = field
            keys.update({"text", field})
        if op == "write":
            if private_session:
                raise ValueError("stdout requires the direct publication transport")
            keys.add("text")
        elif op in ("import", "source-import"):
            keys.add("module")
            if op == "source-import" and "source_integrity" in request:
                keys.add("source_integrity")
        elif private_json and op not in CLOCK_TARGETS and op != UUID4:
            keys.add("value")
            if op in _FILE_READS:
                keys.add("limit")
                if op in _CHUNK_READS:
                    keys.add("offset")
            elif op == "read-env":
                keys.add("fallback")
            elif op in {dns_tools.LOOKUP_OP, async_dns.BEGIN_OP}:
                keys.add("timeout")
            elif op == https_stream.OPEN_OP:
                keys.update({"peer", "timeout", "limit", "chunk"})
            elif op in {https_tools.GET_OP, https_tools.POST_OP, *async_https.BEGIN_OPS}:
                keys.update({"peer", "timeout", "limit"})
                if op in {https_tools.POST_OP, async_https.BEGIN_POST_OP}:
                    keys.update({"hex", "media_type"})
            elif op == task_operations.READY_OP:
                keys.add("kind")
            elif op in task_operations.WAIT_OPS:
                keys.add("timeout_ms")
            elif op == "write-file":
                keys.add("text")
            elif op == "write-bytes":
                keys.add("hex")
            elif op == "normalize-text":
                keys.add("form")
            elif op in _CASING_OPERATIONS:
                keys.update({"locale", "casing_version"})
            elif op in _TZ_OPERATIONS:
                keys.update({"zone", "tzdb_version", "tzdb_sha256"})
                if op == timezone_tools.RESOLVE_OP:
                    keys.add("occurrence")
            elif op in _GRAPHEME_OPERATIONS:
                keys.add("grapheme_version")
                if op == grapheme_tools.SLICE_OP:
                    keys.update({"start", "stop", "result_units"})
                    for field in ("start", "stop"):
                        position = request.get(field)
                        if type(position) is not int or abs(position) > MAX_TEXT_BYTES:
                            raise ValueError("Invalid grapheme slice position")
            elif op == "json-parse-checked":
                keys.add("schema")
            elif op == "governed-call":
                keys.add("name")
        result_limit = None
        if op in _CONFIG_OPERATIONS and "result_units" not in request:
            raise ValueError("Missing configuration result allowance")
        if (
            private_json
            and (
                op in _UNICODE_RESULTS
                or op in _CSV_OPERATIONS
                or op in _JSON_OPERATIONS
                or op in _CONFIG_OPERATIONS
            )
            and "result_units" in request
        ):
            keys.add("result_units")
            result_limit = request["result_units"]
            if op in _TOML_OPERATIONS:
                ceiling = toml_codec.MAX_RESULT_UNITS
            elif op in _JSON_OPERATIONS or op in _YAML_OPERATIONS:
                ceiling = JSON_MAX_RESULT_UNITS
            elif op in _CSV_OPERATIONS:
                ceiling = csv_codec.MAX_RESULT_UNITS
            else:
                ceiling = MAX_TEXT_BYTES + MAX_PARTS
            if type(result_limit) is not int or not 0 <= result_limit <= ceiling:
                raise ValueError("Invalid result allowance")
        allowed = (
            _PRIVATE_OPS
            if private_json
            else (
                "bind",
                "check-write",
                "write",
                "import",
                "source-import",
                "check-read-stdin",
            )
        )
        if op not in allowed or set(request) != keys:
            raise ValueError("unexpected Node broker request")
        authority = request["authority"]
        if type(authority) is not str or not authority.strip():
            raise ValueError("a nonblank host authority is required")
        authority.encode("utf-8")
        if op in _NETWORK_METERED_OPS and network_budget is None and any(
            key in os.environ for key in ("THIRSTY_JS_PYTHON", NETWORK_OPERATIONS_ENV, NETWORK_INPUT_ENV)
        ):
            print("Node network budget requires a verified private broker session", file=stderr)
            return 1
        output = b""
        network_input_bytes = None
        action, target = "write", "stdout"
        operation_module = None
        output_method = None
        if record_field:
            operation_module = (
                js_log.TEST_MODULE if record_field == "report" else js_log.MODULE
            )
            output_method, target = js_log.record_target(
                request[record_field], request["text"], module=operation_module
            )
        source_integrity = None
        parts: tuple[str, ...] = ()
        metadata_path = ""
        limit = 0
        input_root: Path
        env_key = fallback = file_text = ""
        file_bytes = b""
        directory_only = False
        arguments: dict = {}
        if op == "write":
            if type(request["text"]) is not str:
                raise ValueError("write requires text")
            output = request["text"].encode("utf-8") + b"\n"
        elif op == "check-read-stdin":
            action, target = "read", "stdin"
        elif op == "import":
            module = request["module"]
            if type(module) is not str or module not in NODE_MODULES:
                raise ValueError("unexpected standard-library import")
            action, target = "import", module
        elif op == "source-import":
            root = os.environ.get("THIRSTY_JS_SOURCE_ROOT")
            module = request["module"]
            parts = file_parts(module)
            if (
                not root
                or not Path(root).is_absolute()
                or not module.endswith(".thirsty")
            ):
                raise ValueError("unexpected local source import")
            source_integrity = request.get("source_integrity")
            if "source_integrity" in request and type(source_integrity) is not str:
                raise ValueError("unexpected local source integrity digest")
            # This request addresses embedded, already verified bytes. Do not
            # resolve or reopen the guest file after comparing the artifact.
            action, target = "import", str(Path(root).joinpath(*parts))
        elif op in {"governed-call", "validate-governed-context"}:
            if "call_fields" not in request or type(request["value"]) is not str:
                raise ValueError("Invalid governed function context")
            try:
                arguments = decode_governed_snapshot(request["value"])
                permitted = call_fields
                if op == "validate-governed-context":
                    permitted = permitted | {"result"}
                if set(arguments) - permitted:
                    raise ValueError("Invalid governed function argument inventory")
            except (ValueError, RecursionError):
                print("Governance denied: invalid governed context", file=stderr)
                return 2
            if op == "validate-governed-context":
                if expired():
                    return 124
                stdout.write(b"true")
                return 0
            action = request["name"]
            if not is_identifier_spelling(action):
                raise ValueError("Invalid governed function name")
        elif op in PATH_OPERATIONS:
            try:
                pathname_args = path_arguments(op, request["value"])
            except (TypeError, ValueError):
                print("Invalid pathname arguments", file=stderr)
                return GUEST_OPERATION_FAILED
            if op in PATH_READS:
                operation_module = PATH_MODULE
                action, target = "read", path_read_target(op, pathname_args[0])
            else:
                action, target = "import", PATH_MODULE
        elif op in {dns_tools.LOOKUP_OP, async_dns.BEGIN_OP}:
            if op == async_dns.BEGIN_OP and tasks is None:
                raise ValueError("DNS tasks require a verified Node session")
            try:
                dns_name = dns_tools.canonical_name(request["value"])
                dns_timeout = dns_tools.checked_timeout(request["timeout"])
            except ValueError as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
            operation_module = dns_tools.MODULE if op == dns_tools.LOOKUP_OP else async_dns.MODULE
            action, target = "network", dns_tools.TARGET_PREFIX + dns_name
        elif op in {
            async_dns.JOIN_OP, async_dns.CANCEL_OP, async_https.JOIN_OP,
            async_https.CANCEL_OP, task_operations.READY_OP,
        }:
            if tasks is None:
                raise ValueError("Tasks require a verified Node session")
            if op == task_operations.READY_OP:
                kind = request["kind"]
                if type(kind) is not str or kind not in _TASK_MODULES:
                    raise ValueError("Invalid task kind")
                task_module = _TASK_MODULES[kind]
            else:
                task_module = async_dns if op in async_dns.OPS else async_https
            ticket = request["value"]
            if type(ticket) is not str:
                raise ValueError("Invalid task ticket")
            try:
                target = tasks.target(task_module.KIND, ticket, subject=authority)
            except ValueError as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
            operation_module = task_module.MODULE
            action = "network"
        elif op in task_operations.WAIT_OPS:
            if not private_session or tasks is None:
                raise ValueError("Task wait requires a verified Node session")
            try:
                wait_ms = checked_wait_ms(request["timeout_ms"])
                observations = _task_observations(tasks, request["value"], authority)
            except ValueError as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
            action = "network"
        elif op in https_stream.OPS:
            if not private_session or streams is None:
                raise ValueError("HTTPS streaming requires a verified Node session")
            try:
                if op == https_stream.OPEN_OP:
                    stream_request = https_stream.prepare(
                        request["value"], request["peer"], request["timeout"],
                        request["limit"], request["chunk"],
                    )
                    target = stream_request.target
                else:
                    stream_ticket = request["value"]
                    if (type(stream_ticket) is not str or len(stream_ticket) != 32
                            or any(char not in "0123456789abcdef" for char in stream_ticket)):
                        raise ValueError("Invalid HTTPS stream ticket")
                    if op == https_stream.PULL_OP:
                        target = streams.target(stream_ticket, subject=authority)
            except ValueError as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
            operation_module = https_stream.MODULE
            action = "network"
        elif op in {https_tools.GET_OP, https_tools.POST_OP, *async_https.BEGIN_OPS}:
            if op in async_https.BEGIN_OPS and tasks is None:
                raise ValueError("HTTPS tasks require a verified Node session")
            try:
                if op in {https_tools.POST_OP, async_https.BEGIN_POST_OP}:
                    https_request = https_tools.prepare_post(
                        request["value"], request["peer"], https_tools.decode_upload(request["hex"]),
                        request["media_type"], request["timeout"], request["limit"],
                    )
                else:
                    https_request = https_tools.prepare_get(
                        request["value"], request["peer"], request["timeout"], request["limit"]
                    )
            except ValueError as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
            operation_module = async_https.MODULE if op in async_https.BEGIN_OPS else https_tools.MODULE
            action, target = "network", https_request.policy_target
        elif op in _DATA_IMPORTS:
            action, target = "import", _DATA_IMPORTS[op]
        elif op in CLOCK_TARGETS:
            operation_module = TIME_MODULE
            action, target = "read", CLOCK_TARGETS[op]
        elif op in ENTROPY_OPS:
            operation_module = CRYPTO_MODULE
            action = "read"
            if op == RANDOM_BYTES:
                try:
                    count = checked_random_size(request["value"])
                except ValueError:
                    print("Invalid crypto random byte count", file=stderr)
                    return GUEST_OPERATION_FAILED
                target = f"{RANDOM_TARGET_PREFIX}{count}"
            else:
                target = UUID_TARGET
        elif op in READ_TARGETS:
            operation_module, prefix = READ_TARGETS[op]
            action = "read"
            if op in _FILE_READS or op == CHECK_FILE_LINES:
                try:
                    parts = file_parts(request["value"])
                except ValueError:
                    if op not in _CHUNK_READS and op != CHECK_FILE_LINES:
                        raise
                    print("Invalid file chunk path", file=stderr)
                    return GUEST_OPERATION_FAILED
                if op in _CHUNK_READS:
                    offset = decode_file_chunk_offset(request["offset"])
                    limit = file_chunk_limit(request["limit"])
                elif op != CHECK_FILE_LINES:
                    limit = read_limit(request["limit"])
                target = prefix + "/".join(parts)
                try:
                    input_root = Path.cwd()
                except OSError:
                    print("Governed Node input read failed", file=stderr)
                    return GUEST_OPERATION_FAILED
            elif op == "read-env":
                env_key = environment_key(request["value"])
                fallback = text_input(request["fallback"])
                target = prefix + env_key
            else:
                name = request["value"]
                parts = () if name == "." else file_parts(name)
                metadata_path = str(Path.cwd().joinpath(*parts))
                target = prefix + name
        elif op in _FILE_WRITES:
            try:
                spelling = request["value"]
                if type(spelling) is not str:
                    raise ValueError("Expected a relative file path")
                directory_only = op == "remove-entry" and spelling.endswith("/")
                if directory_only and len(spelling.encode("utf-8")) > 4096:
                    raise ValueError("Expected a bounded removal path")
                parts = output_parts(spelling[:-1] if directory_only else spelling)
                relative = "/".join(parts)
                if op == "write-file":
                    file_text = text_input(request["text"])
                else:
                    workdir = Path.cwd()
                    if op == "write-bytes":
                        file_bytes = decode_file_hex(request["hex"])
                    else:
                        destination = str(workdir.joinpath(*parts))
            except (OSError, ValueError):
                if op == "remove-entry":
                    print("Invalid file removal path", file=stderr)
                else:
                    payload = "data" if op == "write-bytes" else "text"
                    print(f"Invalid file output path or {payload}", file=stderr)
                return GUEST_OPERATION_FAILED
            operation_module = WRITE_MODULE
            target = _FILE_WRITES[op] + relative + ("/" if directory_only else "")
        policy = parse_js_policy(
            request["policy"], call_fields=call_fields, context_schema=context_schema
        )
    except (ValueError, RecursionError, SafeExpr.ParseError):
        print("Invalid governed Node broker setup", file=stderr)
        return 1

    if op in {async_dns.CANCEL_OP, async_https.CANCEL_OP}:
        assert tasks is not None
        if expired():
            return 124
        tasks.cancel(task_module.KIND, ticket, subject=authority)
        if expired():
            return 124
        stdout.write(b"true")
        stdout.flush()
        return 0

    if op == https_stream.CLOSE_OP:
        assert streams is not None
        streams.release(stream_ticket, subject=authority)
        stdout.write(b"true")
        stdout.flush()
        return 0

    if op in task_operations.WAIT_OPS:
        for observation in observations:
            effect = ("network", observation.target)
            if (bound is not None and effect not in bound) or (
                observation.effects is not None and effect not in observation.effects
            ):
                print(
                    f"Governance denied: network {observation.target} (effect outside declared bound)",
                    file=stderr,
                )
                return 2

    if (
        bound is not None
        and op not in {"bind", "governed-call", *task_operations.WAIT_OPS}
        and op not in _DATA_IMPORTS
        and (action, target) not in bound
    ):
        print(
            f"Governance denied: {action} {output_method or target} (effect outside declared bound)",
            file=stderr,
        )
        return 2

    budget_value = os.environ.get(BUDGET_ENV)
    budget_path = Path(budget_value) if budget_value is not None else None
    if budget_path is not None and (
        op in _FILE_WRITES or (op in READ_TARGETS and op != "read-env")
    ):
        # These adapters already require exact filesystem names and reject
        # linked traversal. Protect the ledger, its journals and its directory.
        requested = Path.cwd().joinpath(*parts)
        private = budget_path.parent
        if requested.is_relative_to(private) or (
            op == "remove-entry" and private.is_relative_to(requested)
        ):
            print("Governance denied: host file output budget storage", file=stderr)
            return 2

    with ExitStack() as resources:
        audit_db = os.environ.get("THIRSTY_JS_AUDIT_DB")
        require_audit = os.environ.get("THIRSTY_JS_REQUIRE_AUDIT") == "1"
        archive = None
        if audit_db:
            try:
                archive = resources.enter_context(
                    TarlAuditArchive(audit_db, create=False)
                )
            except (OSError, sqlite3.Error):
                archive = None
        if require_audit and archive is None:
            print("Governance denied: Node audit archive unavailable", file=stderr)
            return 2
        launch_binding = None
        if archive is not None:
            try:
                launch_binding = LaunchBinding.from_dict(
                    load_context_json(os.environ.get("THIRSTY_JS_LAUNCH_BINDING", ""))
                )
                if launch_binding.host != "node":
                    raise ValueError("Expected Node launch binding")
                if op == "source-import" and source_integrity is None:
                    raise ValueError("Missing verified source integrity digest")
            except ValueError:
                print(
                    "Governance denied: invalid Node audit launch binding", file=stderr
                )
                return 2
        runtime = (
            TarlRuntime(policy, launch_binding=launch_binding)
            .set_archive(archive)
            .set_require_audit(require_audit)
        )
        resources.callback(runtime.shutdown)
        if context_schema is not None:
            runtime.set_context_schema(context_schema)
        if not runtime.ensure_context_schema():
            print("Invalid governed stdout broker schema", file=stderr)
            return 1
        broker = CapabilityBroker(
            runtime,
            authority=authority,
            source_integrity=source_integrity if launch_binding is not None else None,
        )
        if op == "bind":
            return 0
        if op == "governed-call":
            try:
                context = governed_call_context(
                    action, arguments, broker._authority_context()
                )
                expected = prepare_context(context).original_context_hash
                call_decision, call_proof = runtime.evaluate_with_proof(context)
                admitted = (
                    call_decision.verdict == TarlVerdict.ALLOW
                    and positive_context_authority_admissible(call_proof)
                    and call_proof.original_context_hash == expected
                )
            except Exception:
                admitted = False
            if expired():
                return 124
            if not admitted:
                print("Governance denied: governed function policy", file=stderr)
                return 2
            stdout.write(b"true")
            return 0
        try:
            if op in task_operations.WAIT_OPS:
                assert tasks is not None
                policy_binding = runtime.policy
                policy_revision = runtime.policy_revision
                audit_revision = runtime._audit_configuration_revision

                def authorize_observation() -> None:
                    for watched in observations:
                        data_checkpoint()
                        broker.require("import", watched.module)
                        broker.require("network", watched.target)
                    if (
                        runtime.policy is not policy_binding
                        or runtime.policy_revision != policy_revision
                        or runtime._audit_configuration_revision != audit_revision
                    ):
                        raise PublicationIntentDenied(
                            "task wait policy or audit configuration changed during authorization"
                        )

                try:
                    wait_group = (
                        tasks.wait_all if op == task_operations.WAIT_ALL_OP else tasks.wait_any
                    )
                    completed = wait_group(
                        tuple(item.handle for item in observations), wait_ms,
                        data_checkpoint, authorize_observation, subject=authority,
                    )
                except (_DataDeadline, TaskCancelled):
                    return 124
                stdout.write(json.dumps(completed).encode("ascii"))
                stdout.flush()
                return 0
            if operation_module is not None:
                broker.require("import", operation_module)
            if op == "remove-entry":
                require_unprotected_audit_destination(
                    archive,
                    destination,
                    denial="file removal would remove audit storage",
                )
            decision = broker.require(action, target)
            if op == https_stream.PULL_OP:
                assert streams is not None

                def authorize_delivery_chunk(_chunk: bytes | None) -> None:
                    broker.require("import", https_stream.MODULE)
                    broker.require("network", target)

                try:
                    chunk = streams.pull(
                        stream_ticket, data_checkpoint, subject=authority,
                        authorize_delivery=authorize_delivery_chunk,
                    )
                except _DataDeadline:
                    return 124
                except (OSError, ValueError) as error:
                    print(str(error), file=stderr)
                    return GUEST_OPERATION_FAILED
                network_input_bytes = len(chunk) if chunk is not None else 0
                output = json.dumps(None if chunk is None else chunk.hex()).encode("ascii")
            if op == "make-directory":
                try:
                    missing = missing_directories(destination)
                    planned = tuple(path.relative_to(workdir) for path in missing)
                    if planned and not planned[0].parts:
                        raise ValueError("Cannot create the working directory")
                except (OSError, ValueError):
                    print("Governed Node directory planning failed", file=stderr)
                    return GUEST_OPERATION_FAILED
                for parent in planned[:-1]:
                    parent_target = MKDIR_TARGET_PREFIX + parent.as_posix()
                    if bound is not None and ("write", parent_target) not in bound:
                        print(
                            f"Governance denied: write {parent_target} (effect outside declared bound)",
                            file=stderr,
                        )
                        return 2
                    broker.require("write", parent_target)
                    if expired():
                        return 124
        except PublicationIntentDenied as error:
            print(f"Governance denied: {error}", file=stderr)
            return 2
        except CapabilityDenied as denial:
            denied_action, denied_target = denial.action, denial.target
            if output_method is not None and denied_action == "write":
                denied_target = output_method
            print(
                f"Governance denied: {denied_action} {denied_target} ({denial.decision.verdict.value})",
                file=stderr,
            )
            return 2
        except Exception:
            print(f"Governance denied: {action} policy evaluation failed", file=stderr)
            return 2
        if expired():
            return 124
        if network_budget is not None and op in _NETWORK_DISPATCH_OPS:
            try:
                network_budget.spend(operations=1)
            except NetworkBudgetExceeded as error:
                print(f"execution stopped: {error}", file=stderr)
                return 1
        if op in PATH_OPERATIONS:
            try:
                output = path_response(op, pathname_args)
            except (OSError, TypeError, ValueError):
                print("Pathname operation failed", file=stderr)
                return GUEST_OPERATION_FAILED
        elif (
            op in _UNICODE_RESULTS
            or op == grapheme_tools.COUNT_OP
            or op in _CSV_OPERATIONS
        ):
            data_operation: Callable[..., object]
            data_args: tuple[object, ...]
            if op in _CSV_OPERATIONS:
                data_operation = _CSV_OPERATIONS[op]
                data_args = (request["value"],)
                failure = ""
            elif op in _GRAPHEME_OPERATIONS:
                if request["grapheme_version"] != UNICODE_VERSION:
                    print("Incompatible Unicode grapheme data version", file=stderr)
                    return 1
                data_operation = _GRAPHEME_OPERATIONS[op]
                data_args = (request["value"],)
                if op == grapheme_tools.SLICE_OP:
                    data_args += (request["start"], request["stop"])
                failure = "Grapheme operation failed"
            elif op in _CASING_OPERATIONS:
                if request["casing_version"] != CASING_VERSION:
                    print("Incompatible Unicode casing data version", file=stderr)
                    return 1
                data_operation = _CASING_OPERATIONS[op]
                data_args = (request["value"], request["locale"])
                failure = "Casing operation failed"
            else:
                data_operation = normalize
                data_args = (request["value"], request["form"])
                failure = "Text normalization failed"
            try:
                output = _bounded_data_reply(result_limit, data_operation, *data_args)
            except ExecutionStopped as error:
                print(error, file=stderr)
                if error.reason == TOTAL_SEQUENCE_LIMIT_ERROR:
                    return SEQUENCE_STOP_STATUS
                return 1
            except (TypeError, ValueError) as error:
                print(f"{failure}: {error}" if failure else str(error), file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in _TZ_OPERATIONS:
            if (
                request["tzdb_version"] != TZDB_VERSION
                or request["tzdb_sha256"] != TZDB_SHA256
            ):
                print("Incompatible bundled IANA time zone data", file=stderr)
                return 1
            try:
                value = request["value"]
                if op == timezone_tools.RESOLVE_OP:
                    zone_result: str | int = timezone_tools.resolve_local(
                        value, request["zone"], request["occurrence"]
                    )
                else:
                    if (
                        type(value) is not str
                        or len(value) > 19
                        or not re.fullmatch(r"0|-?[1-9][0-9]*", value)
                    ):
                        raise ValueError("Expected a Unix-microsecond integer")
                    zone_result = _TZ_INSTANT_OPERATIONS[op](int(value), request["zone"])
                output = json.dumps(str(zone_result), ensure_ascii=True).encode("ascii")
            except (TypeError, ValueError) as error:
                print(f"Time zone operation failed: {error}", file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in {async_dns.BEGIN_OP, *async_https.BEGIN_OPS}:
            assert tasks is not None
            try:
                if op == async_dns.BEGIN_OP:
                    task_ticket = async_dns.start(tasks, dns_name, dns_timeout, subject=authority)
                else:
                    task_ticket = async_https.start(tasks, https_request, subject=authority)
                output = json.dumps(task_ticket).encode("ascii")
            except TaskCancelled:
                return 124
            except (OSError, ValueError) as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
        elif op == task_operations.READY_OP:
            assert tasks is not None
            ready = tasks.ready(task_module.KIND, ticket, subject=authority)
            output = b"true" if ready else b"false"
        elif op in {async_dns.JOIN_OP, async_https.JOIN_OP}:
            assert tasks is not None
            assert operation_module is not None

            def authorize_delivery() -> None:
                broker.require("import", operation_module)
                broker.require(action, target)

            try:
                if op == async_dns.JOIN_OP:
                    addresses = tasks.join(
                        async_dns.KIND, ticket, data_checkpoint, subject=authority,
                        authorize_delivery=authorize_delivery,
                    )
                    network_input_bytes = sum(len(address) for address in addresses)
                    output = json_value_reply(list(addresses))
                else:
                    https_response = tasks.join(
                        async_https.KIND, ticket, data_checkpoint, subject=authority,
                        authorize_delivery=authorize_delivery,
                    )
                    network_input_bytes = https_tools.response_body_size(https_response)
                    output = _https_reply(https_response)
            except (_DataDeadline, TaskCancelled):
                return 124
            except CapabilityDenied as denial:
                print(
                    f"Governance denied: {denial.action} {denial.target} ({denial.decision.verdict.value})",
                    file=stderr,
                )
                return 2
            except TimeoutError as error:
                print("DNS lookup timed out" if op == async_dns.JOIN_OP else str(error), file=stderr)
                return GUEST_OPERATION_FAILED
            except (OSError, ValueError) as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
        elif op == dns_tools.LOOKUP_OP:
            try:
                resolved = dns_tools.lookup(dns_name, dns_timeout, checkpoint=data_checkpoint)
                network_input_bytes = sum(len(address) for address in resolved)
                output = json_value_reply(resolved)
            except _DataDeadline:
                return 124
            except TimeoutError:
                print("DNS lookup timed out", file=stderr)
                return GUEST_OPERATION_FAILED
            except (OSError, ValueError):
                print("DNS lookup failed", file=stderr)
                return GUEST_OPERATION_FAILED
        elif op == https_stream.OPEN_OP:
            assert streams is not None
            try:
                stream_ticket = streams.open(stream_request, data_checkpoint, subject=authority)
                output = json.dumps(stream_ticket).encode("ascii")
            except _DataDeadline:
                return 124
            except (OSError, ValueError) as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in {https_tools.GET_OP, https_tools.POST_OP}:
            try:
                reply = https_tools.dispatch_prepared(https_request, checkpoint=data_checkpoint)
                network_input_bytes = https_tools.response_body_size(reply)
                output = _https_reply(reply)
            except _DataDeadline:
                return 124
            except (OSError, ValueError) as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in _URL_OPERATIONS:
            try:
                output = json_value_reply(_URL_OPERATIONS[op](request["value"]))
            except (TypeError, ValueError) as error:
                print(f"URL operation failed: {error}", file=stderr)
                return GUEST_OPERATION_FAILED
        elif op == SQLITE_SNAPSHOT_OPERATION:
            try:
                output = snapshot_response(request["value"], data_checkpoint)
            except _DataDeadline:
                return 124
            except (TypeError, ValueError) as error:
                print(str(error), file=stderr)
                return GUEST_OPERATION_FAILED
        elif op == CRYPTO_COMPUTE or op in ENTROPY_OPS:
            try:
                output = crypto_response(op, request.get("value"))
            except (OSError, TypeError, ValueError):
                print("Crypto operation failed", file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in _JSON_OPERATIONS or op in _CONFIG_OPERATIONS:
            label = op.partition("-")[0].upper()
            try:
                with _result_allowance(result_limit):
                    if op in _CONFIG_OPERATIONS:
                        output = configuration_response(op, request["value"])
                    else:
                        output = json_response(
                            op, request["value"], request.get("schema")
                        )
            except ExecutionStopped as error:
                print(error, file=stderr)
                if error.reason == TOTAL_SEQUENCE_LIMIT_ERROR:
                    return SEQUENCE_STOP_STATUS
                return 1
            except GuestOperationError as error:
                print(f"{label} operation failed: {error}", file=stderr)
                return GUEST_OPERATION_FAILED
            except (TypeError, ValueError, RecursionError):
                print(f"Invalid governed Node {label} operation", file=stderr)
                return 1
        elif op in CLOCK_TARGETS:
            try:
                sample = now() if op == "clock-now" else str(epoch_ms())
                output = json.dumps(sample, ensure_ascii=True).encode("ascii")
            except (OSError, OverflowError, ValueError):
                print("Governed Node clock read failed", file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in READ_TARGETS:
            try:
                data: str | bool | list[str]
                if op in _FILE_READS:
                    if budget_path is None and "THIRSTY_JS_PYTHON" in os.environ:
                        raise NodeFileInputBudgetError("Node file input budget unavailable")
                    payload_reader = (
                        partial(read_node_file_input, budget_path)
                        if budget_path is not None else None
                    )
                    if op in _CHUNK_READS:
                        raw_payload = read_file_chunk(
                            parts, offset, limit, root=input_root, payload_reader=payload_reader
                        )
                    else:
                        raw_payload = read_file_bytes(
                            parts, limit, root=input_root, payload_reader=payload_reader
                        )
                    data = (
                        text_input(raw_payload.decode("utf-8"))
                        if op == "read-file" else raw_payload.hex()
                    )
                elif op == CHECK_FILE_LINES:
                    data = True
                elif op == "read-env":
                    data = text_input(os.environ.get(env_key, fallback))
                elif op == "file-exists":
                    data = canonical_exists(metadata_path)
                else:
                    data = list_canonical_directory(metadata_path, bounded=True)
                output = json.dumps(data, ensure_ascii=True).encode("ascii")
            except NodeFileInputBudgetExceeded:
                return FILE_INPUT_STOP_STATUS
            except NodeFileInputBudgetError as error:
                print(str(error), file=stderr)
                return 1
            except (OSError, ValueError):
                print("Governed Node input read failed", file=stderr)
                return GUEST_OPERATION_FAILED
        elif op in _FILE_WRITES:
            operation = {
                "make-directory": "directory creation",
                "remove-entry": "file removal",
            }.get(op, "file publication")

            def before_mutation():
                if expired():
                    raise _OutputDeadline

            try:
                if op in {"write-file", "write-bytes"}:

                    def reserve_bytes(size: int) -> None:
                        if budget_path is None:
                            if "THIRSTY_JS_PYTHON" in os.environ:
                                raise NodeFileOutputBudgetError(
                                    "Node file output budget unavailable"
                                )
                            return
                        before_mutation()
                        reserve_file_output(budget_path, size)
                        before_mutation()

                    @contextmanager
                    def publish_output(destination: str):
                        with PublicationDispatch(destination=destination) as dispatch:
                            approval = broker.require(action, target)
                            dispatch.prepare(runtime, approval.proof)
                            dispatch.check_authorization_windows()

                            def apply_publication(apply):
                                before_mutation()
                                dispatch.publish(apply)

                            yield apply_publication

                    if op == "write-file":
                        count = write_file_atomic(
                            relative,
                            file_text,
                            before_publish=before_mutation,
                            publication=publish_output,
                            reserve_bytes=reserve_bytes,
                        )
                    else:
                        count = write_bytes_atomic(
                            relative,
                            file_bytes,
                            root=workdir,
                            before_publish=before_mutation,
                            publication=publish_output,
                            reserve_bytes=reserve_bytes,
                        )
                    output = str(count).encode("ascii")
                elif op == "make-directory":
                    created = create_canonical_directories(
                        destination, missing, before_mutation
                    )
                    output = json.dumps(created).encode("ascii")
                elif op == "remove-entry":
                    removed = remove_canonical_entry(
                        destination, before_mutation, directory_only=directory_only
                    )
                    output = json.dumps(removed).encode("ascii")
            except _OutputDeadline:
                return 124
            except NodeFileOutputBudgetExceeded as error:
                print(str(error), file=stderr)
                return FILE_OUTPUT_STOP_STATUS
            except NodeFileOutputBudgetError as error:
                print(str(error), file=stderr)
                return 1
            except (CapabilityDenied, PublicationIntentDenied):
                print(f"Governance denied: {operation}", file=stderr)
                return 2
            except PublicationOutcomeUnavailable as error:
                print(str(error), file=stderr)
                return 1
            except (OSError, ValueError):
                print(f"Governed Node {operation} failed", file=stderr)
                return GUEST_OPERATION_FAILED
        if op == "write":
            try:
                with PublicationDispatch() as dispatch:
                    dispatch.prepare(runtime, decision.proof)
                    dispatch.check_authorization_windows()
                    if expired():
                        return 124

                    def write_and_flush():
                        if stdout.write(output) != len(output):
                            raise OSError("Short stdout write")
                        stdout.flush()

                    dispatch.publish(write_and_flush)
            except PublicationIntentDenied as error:
                print(f"Governance denied: {error}", file=stderr)
                return 2
            except PublicationOutcomeUnavailable as error:
                print(str(error), file=stderr)
                return 1
        elif private_json:
            if expired():
                return 124
            if network_budget is not None and network_input_bytes is not None:
                try:
                    network_budget.spend(input_bytes=network_input_bytes)
                except NetworkBudgetExceeded as error:
                    print(f"execution stopped: {error}", file=stderr)
                    return 1
            stdout.write(output)
            stdout.flush()
        return 0
    # An exit callback can suppress a failure before the broker returns a status.
    print("Governed Node broker exited without a result", file=stderr)
    return 1


def _session_network_budget() -> NetworkBudget | None:
    operations = os.environ.get(NETWORK_OPERATIONS_ENV)
    input_bytes = os.environ.get(NETWORK_INPUT_ENV)
    if operations is None and input_bytes is None:
        return None
    if (
        operations is None or re.fullmatch(r"[0-9]{1,19}", operations) is None
        or input_bytes is None or re.fullmatch(r"[0-9]{1,19}", input_bytes) is None
    ):
        raise ValueError("Invalid Node network limit configuration")
    return NetworkBudget(int(operations), int(input_bytes))


def _serve_stdout_session() -> int:
    """Keep the pipe and process alive, with fresh admission for every request."""
    mode = os.fstat(3).st_mode
    if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)):
        raise ValueError("Missing stdout broker control pipe")

    def publish(request: BinaryIO, _reply: BinaryIO, diagnostics: TextIO) -> int:
        # Never copy output into the acknowledgment or replay a lost response.
        return _serve(request, sys.stdout.buffer, diagnostics, stdout_session=True)

    with os.fdopen(3, "wb") as control:
        return serve_session(sys.stdin.buffer, control, publish)


def main() -> int:
    try:
        arguments = sys.argv[1:]
        if arguments == ["--stdout-session"]:
            return _serve_stdout_session()
        if arguments == ["--private-session"]:
            network_budget = _session_network_budget()
            deadline = int(os.environ.get("THIRSTY_JS_DEADLINE_NS", "0"))

            def check_background() -> None:
                if deadline and monotonic_ns() >= deadline:
                    raise TaskCancelled("Task cancelled by Node deadline")

            tasks = TaskScope(check_background)
            streams = https_stream.HttpsStreamScope()
            with ExitStack() as resources:
                resources.callback(tasks.close)
                resources.callback(streams.close)
                return serve_session(
                    sys.stdin.buffer,
                    sys.stdout.buffer,
                    partial(
                        _serve, private_json=True, private_session=True, tasks=tasks,
                        streams=streams, network_budget=network_budget,
                    ),
                )
        if arguments not in ([], ["--private-json"]):
            raise ValueError("unknown Node broker mode")
        return _serve(
            sys.stdin.buffer,
            sys.stdout.buffer,
            sys.stderr,
            private_json=bool(arguments),
        )
    except Exception:
        print("Governed stdout broker failed", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""
Thirsty-Lang Module System
Import resolution, standard-library namespaces, and global builtins.
"""

import codecs
import json
import operator
import os
import secrets
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from utf.thirsty_lang import (
    async_dns,
    async_https,
    binary_codec,
    casing_tools,
    crypto_tools,
    csv_codec,
    decimal_statistics,
    decimal_value,
    dns_tools,
    grapheme_tools,
    https_stream,
    https_tools,
    json_output,
    process_lifecycle,
    task_operations,
    text_tools,
    time_tools,
    timezone_tools,
    url_tools,
)
from utf.thirsty_lang.execution import (
    charge_network,
    charge_sequence_result,
    check_integer_arithmetic,
    checkpoint_execution,
)
from utf.thirsty_lang.file_lines import read_lines
from utf.thirsty_lang.generator_cursor import managed_iteration
from utf.thirsty_lang.governed_values import is_registered_enum_member
from utf.thirsty_lang.js_input import FILE_CHUNKS_MODULE, FILE_LINES_MODULE, read_chunk
from utf.thirsty_lang.json_schema import parse_checked_json, parse_json
from utf.thirsty_lang.mutable_contracts import (
    check_dictionary_entry,
    check_dictionary_size,
    checked_append,
    checked_removal,
    checked_setitem,
)
from utf.thirsty_lang.range_value import RANGE_MODULE, RangeValue
from utf.thirsty_lang.sequence_comparison import compare_values, stable_sort
from utf.thirsty_lang.sequences import (
    COLLECTION_KEY_BYTES_PER_STEP,
    MAX_COLLECTION_KEY_DEPTH,
    MAX_COLLECTION_KEY_NODES,
    MAX_SEQUENCE_RESULT_UNITS,
    RESERVOIR_MODULE,
    get_index,
)
from utf.thirsty_lang.source_limits import (
    SourceImportBudget,
    SourceImportLimitError,
    SourceLimitError,
    normalize_source,
    read_source_bytes,
    read_source_stream,
    read_source_text,
)
from utf.thirsty_lang.stream_tools import filter_items, map_items, take
from utf.thirsty_lang.unfold_value import UNFOLD_MODULE, unfold

# Module cache: store resolved modules by import path
ModuleCache: dict[str, object] = {}


# ============================================================
# Sensitive stdlib capability metadata (single source of truth)
# ============================================================
#
# Maps each sensitive stdlib namespace to the explicit capability *action* of
# every side-effecting function it exposes. Actions are constrained to a closed
# vocabulary — {"read", "write", "network", "execute"} — so the governed-runtime
# capability broker can gate imported stdlib calls without per-call guesswork.
# The interpreter wraps these callables in governed mode and routes each through
# the capability gate with the action declared here.
SENSITIVE_STDLIB_CAPABILITIES: dict[str, dict[str, str]] = {
    "thirst::time": {"now": "read", "epoch_ms": "read", "sleep": "execute"},
    "thirst::crypto": {"random_bytes": "read", "uuid4": "read"},
    "thirst::path": {"absolute": "read", "relative": "read"},
    FILE_CHUNKS_MODULE: {"read": "read"},
    FILE_LINES_MODULE: {"read": "read"},
    "thirst::fs": {
        "read_file": "read",
        "read_bytes": "read",
        "exists": "read",
        "list_dir": "read",
        "write_file": "write",
        "write_file_atomic": "write",
        "write_bytes_atomic": "write",
        "mkdir": "write",
        "remove": "write",
    },
    dns_tools.MODULE: {"lookup": "network"},
    async_dns.MODULE: {"begin": "network", "join": "network"},
    async_https.MODULE: {"begin_get": "network", "begin_post": "network", "join": "network"},
    https_tools.MODULE: {"get": "network", "post": "network"},
    https_stream.MODULE: {"get": "network"},
    task_operations.MODULE: {
        "join": "network", "ready": "network", "wait_any": "network", "wait_all": "network",
    },
    "thirst::http": {
        "get": "network",
        "post": "network",
        "put": "network",
        "delete": "network",
    },
    "thirst::net": {
        "tcp_connect": "network",
        "tcp_listen": "network",
        "tcp_accept": "network",
        "tcp_send": "network",
        "tcp_receive": "network",
        "udp_send": "network",
        "udp_bind": "network",
        "udp_receive": "network",
        "close": "network",
    },
    "thirst::env": {
        "get": "read",
        "all": "read",
        "set": "write",
    },
    "thirst::process": {
        "run": "execute",
        "exit": "execute",
        "args": "read",
        "pid": "read",
    },
    "thirst::log": {
        "info": "write",
        "warn": "write",
        "error": "write",
        "debug": "write",
    },
    "thirst::test": {
        "describe": "write",
        "it": "write",
    },
    "thirst::sqlite": {
        "connect": "write",
        "query": "read",
        "execute": "write",
        "close": "write",
    },
}


# Explicit review of exports that perform no direct ambient operation. These
# are not a claim of immutable/pure values: reservoir/JSON helpers can mutate
# guest containers, and collection/test helpers call their provided callbacks.
# Runtime wrappers retain execution restrictions for those callback paths.
NO_AMBIENT_STDLIB_EXPORTS: dict[str, frozenset[str]] = {
    RANGE_MODULE: frozenset({"between"}),
    UNFOLD_MODULE: frozenset({"unfold", "take", "map", "filter"}),
    decimal_value.MODULE: frozenset(
        {
            "parse",
            "from_int",
            "to_int",
            "divide",
            "quantize",
            "format",
            "sum",
            "mean",
            "median",
        }
    ),
    grapheme_tools.MODULE: frozenset({"split", "count", "slice"}),
    casing_tools.MODULE: frozenset({"lower", "upper"}),
    decimal_statistics.MODULE: frozenset(
        {"variance", "sample_variance", "stddev", "sample_stddev"}
    ),
    binary_codec.MODULE: frozenset({"encode_int", "decode_int"}),
    text_tools.TEXT_MODULE: frozenset(
        {
            "split",
            "join",
            "replace",
            "find",
            "starts_with",
            "ends_with",
            "trim",
            "normalize",
        }
    ),
    timezone_tools.MODULE: frozenset(
        {"format_local", "offset_seconds", "resolve_local"}
    ),
    url_tools.MODULE: frozenset({"parse_http", "encode_component", "decode_component"}),
    time_tools.TIME_MODULE: frozenset(
        {
            "add_days",
            "add_months",
            "days_between",
            "weekday",
            "parse_instant",
            "format_instant",
            "utc_date",
        }
    ),
    "thirst::crypto": frozenset(
        {
            "sha256",
            "sign",
            "ed25519_sign",
            "verify",
            "ed25519_verify",
            "public_key",
            "hmac",
            "hmac_sha256",
            "verify_hmac",
        }
    ),
    RESERVOIR_MODULE: frozenset({"size", "push", "pop", "get", "flood"}),
    "thirst::fs": frozenset(),
    "thirst::path": frozenset({"join", "dirname", "basename", "ext"}),
    "thirst::json": frozenset({"parse", "parse_checked", "stringify", "get", "set"}),
    csv_codec.MODULE: frozenset({"parse", "stringify"}),
    "thirst::http": frozenset(),
    dns_tools.MODULE: frozenset(),
    async_dns.MODULE: frozenset({"cancel"}),
    async_https.MODULE: frozenset({"cancel"}),
    https_tools.MODULE: frozenset(),
    https_stream.MODULE: frozenset(),
    task_operations.MODULE: frozenset({"cancel"}),
    "thirst::env": frozenset(),
    "thirst::process": frozenset(),
    "thirst::log": frozenset(),
    "thirst::test": frozenset(
        {"assert_eq", "assert_ne", "assert_true", "assert_raises"}
    ),
    "thirst::collections": frozenset(
        {
            "map",
            "filter",
            "reduce",
            "sort",
            "unique",
            "flatten",
            "zip",
            "dict",
            "keys",
            "values",
            "items",
            "has",
            "with_item",
            "merge",
            "tuple",
            "set",
            "set_union",
            "set_intersection",
            "set_difference",
            "bytes",
            "encode_utf8",
            "decode_utf8",
            "to_list",
            "kind",
            "group_by",
            "sum",
        }
    ),
    FILE_CHUNKS_MODULE: frozenset(),
    FILE_LINES_MODULE: frozenset(),
    "thirst::net": frozenset(),
    "thirst::sqlite": frozenset({"query_snapshot"}),
    "thirst::yaml": frozenset({"parse", "dump"}),
    "thirst::tscgb": frozenset({"encode", "decode"}),
    "thirst::toml": frozenset({"parse", "dump"}),
}


def validate_stdlib_exports(module_path: str, module: object) -> None:
    """Refuse stdlib exports that lack an explicit, consistent classification.

    Validate resolved and cached dictionaries before guest exposure. File module
    exports follow source execution restrictions instead of this stdlib ledger.
    """
    if (
        module_path not in STDLIB_MODULES
        or module_path not in NO_AMBIENT_STDLIB_EXPORTS
    ):
        raise ImportError(f"Unreviewed standard-library namespace: {module_path}")
    effects = SENSITIVE_STDLIB_CAPABILITIES.get(module_path, {})
    no_ambient = NO_AMBIENT_STDLIB_EXPORTS[module_path]
    if (
        not isinstance(effects, dict)
        or not isinstance(no_ambient, frozenset)
        or any(type(name) is not str for name in (*effects, *no_ambient))
        or any(
            type(action) is not str
            or action not in {"read", "write", "network", "execute"}
            for action in effects.values()
        )
        or set(effects) & no_ambient
    ):
        raise ImportError(f"Invalid standard-library classification: {module_path}")
    if not isinstance(module, dict) or any(type(name) is not str for name in module):
        raise ImportError(f"Invalid standard-library export dictionary: {module_path}")
    expected = set(effects) | no_ambient
    if set(module) != expected:
        raise ImportError(
            f"Unreviewed or missing standard-library exports: {module_path}"
        )
    if any(not callable(value) for value in module.values()):
        raise ImportError(f"Standard-library exports must be callable: {module_path}")


# ============================================================
# Stdlib Namespace Implementations
# ============================================================


def _make_text_module() -> dict:
    return {
        "split": text_tools.split,
        "join": text_tools.join,
        "replace": text_tools.replace,
        "find": text_tools.find,
        "starts_with": text_tools.starts_with,
        "ends_with": text_tools.ends_with,
        "trim": text_tools.trim,
        "normalize": text_tools.normalize,
    }


def _make_grapheme_module() -> dict:
    return {
        "split": grapheme_tools.split,
        "count": grapheme_tools.count,
        "slice": grapheme_tools.slice_text,
    }


def _make_time_module() -> dict:
    """thirst::time — Calendar operations and governed host-clock effects."""

    def sleep(seconds: float) -> None:
        time.sleep(seconds)

    return {
        **time_tools.CALENDAR_EXPORTS,
        "now": time_tools.now,
        "epoch_ms": time_tools.epoch_ms,
        "sleep": sleep,
    }


def _make_crypto_module() -> dict:
    return {
        **crypto_tools.COMPUTATIONS,
        "random_bytes": crypto_tools.random_bytes,
        "uuid4": crypto_tools.uuid4,
    }


def _make_reservoir_module() -> dict:
    """thirst::reservoir — Reservoir (list) operations."""

    def size(r: list) -> int:
        if not isinstance(r, list):
            raise TypeError("reservoir.size requires a list")
        return len(r)

    def push(r: list, v: object) -> int:
        return _list_push(r, v)

    def pop(r: list) -> object:
        return _list_pop(r)

    def get(r: list, i: int) -> object:
        if not isinstance(r, list) or type(i) is not int:
            raise TypeError("reservoir.get requires a list and integer index")
        return r[i] if 0 <= i < len(r) else None

    def flood(r: list, v: object) -> list:
        return _list_flood(r, v)

    return {
        "size": size,
        "push": push,
        "pop": pop,
        "get": get,
        "flood": flood,
    }


def _make_fs_module() -> dict:
    """thirst::fs — File system operations."""
    from utf.thirsty_lang.execution import read_file_payload
    from utf.thirsty_lang.file_output import (
        create_canonical_directories,
        remove_canonical_entry,
        write_bytes_atomic,
        write_canonical_file,
        write_file_atomic,
    )
    from utf.thirsty_lang.js_input import (
        canonical_exists,
        file_path_string,
        list_canonical_directory,
        open_canonical_input,
        read_bytes,
        read_file_up_to,
    )

    def read_file(
        path: str, max_bytes: int | None = None, *, confined_path: str | None = None
    ) -> str:
        """Read UTF-8 text, optionally bounding bytes before allocation/parsing."""
        path = file_path_string(path)
        if max_bytes is not None and (
            type(max_bytes) is not int or not 0 <= max_bytes <= 64 * 1024 * 1024
        ):
            raise ValueError("max_bytes must be an integer from 0 to 67108864")
        def read(size: int) -> bytes:
            reader = (
                open_canonical_input(confined_path, buffering=0)
                if confined_path is not None
                else open(path, "rb", buffering=0)
            )
            with reader as stream:
                return stream.read() if size < 0 else read_file_up_to(stream, size)

        data = read_file_payload(read, -1 if max_bytes is None else max_bytes + 1)
        if max_bytes is not None and len(data) > max_bytes:
            raise ValueError("read_file input exceeds max_bytes")
        return data.decode("utf-8")

    def write_file(
        path: str,
        data: str,
        *,
        confined_path: str | None = None,
        before_write: Callable[[], None] | None = None,
        reserve_bytes: Callable[[int], None] | None = None,
    ) -> int:
        if reserve_bytes is not None:
            if not isinstance(data, str):
                raise TypeError("File output requires text")
            # Legacy writes preserve the host's encoding and newline handling.
            # Size the canonical UTF-8 text with a bounded intermediate buffer.
            size = sum(
                len(data[start : start + 65_536].encode("utf-8"))
                for start in range(0, len(data), 65_536)
            )
            reserve_bytes(size)
        if confined_path is not None:
            return write_canonical_file(confined_path, data, before_write=before_write)
        with open(path, "w") as f:
            return f.write(data)

    def exists(path: str, *, confined_path: str | None = None) -> bool:
        return (
            canonical_exists(confined_path)
            if confined_path is not None
            else os.path.exists(path)
        )

    def list_dir(path: str, *, confined_path: str | None = None) -> list[str]:
        return (
            list_canonical_directory(confined_path)
            if confined_path is not None
            else os.listdir(path)
        )

    def mkdir(
        path: str,
        *,
        confined_path: str | None = None,
        missing: tuple[Path, ...] = (),
        checkpoint: Callable[[], None] | None = None,
    ) -> bool:
        if confined_path is not None:
            if checkpoint is None:
                raise ValueError(
                    "Guarded directory creation requires an execution checkpoint"
                )
            return create_canonical_directories(confined_path, missing, checkpoint)
        os.makedirs(path, exist_ok=True)
        return True

    def remove(
        path: str,
        *,
        confined_path: str | None = None,
        checkpoint: Callable[[], None] | None = None,
    ) -> bool:
        if confined_path is not None:
            if checkpoint is None:
                raise ValueError("Guarded removal requires an execution checkpoint")
            spelling = path.replace(os.altsep, os.sep) if os.altsep else path
            tail = spelling.rstrip(os.sep).rsplit(os.sep, 1)[-1]
            if tail in {".", ".."}:
                raise ValueError("Removal requires a named entry")
            return remove_canonical_entry(
                confined_path, checkpoint, directory_only=spelling.endswith(os.sep)
            )
        if os.path.isfile(path):
            os.remove(path)
            return True
        elif os.path.isdir(path):
            os.rmdir(path)
            return True
        return False

    return {
        "read_file": read_file,
        "read_bytes": read_bytes,
        "write_file": write_file,
        "write_file_atomic": write_file_atomic,
        "write_bytes_atomic": write_bytes_atomic,
        "exists": exists,
        "list_dir": list_dir,
        "mkdir": mkdir,
        "remove": remove,
    }


def _make_path_module() -> dict:
    """thirst::path — Path manipulation."""

    def join(*parts: str) -> str:
        return os.path.join(*parts)

    def dirname(p: str) -> str:
        return os.path.dirname(p)

    def basename(p: str) -> str:
        return os.path.basename(p)

    def ext(p: str) -> str:
        _, extension = os.path.splitext(p)
        return extension

    def absolute(p: str) -> str:
        return os.path.abspath(p)

    def relative(p: str, start: str = ".") -> str:
        return os.path.relpath(p, start)

    return {
        "join": join,
        "dirname": dirname,
        "basename": basename,
        "ext": ext,
        "absolute": absolute,
        "relative": relative,
    }


def _make_json_module() -> dict:
    """thirst::json — JSON parsing and serialization."""
    import math

    def finite_float(value: str) -> float:
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("JSON numbers must be finite")
        return parsed

    def reject_constant(value: str) -> object:
        raise ValueError(f"Invalid JSON constant: {value}")

    def decode(s: str, parse_float: Callable[[str], float] = finite_float) -> object:
        return json.loads(
            s,
            object_pairs_hook=_unique_json_object,
            parse_float=parse_float,
            parse_constant=reject_constant,
        )

    def parse(s: str) -> object:
        return parse_json(s, decode)

    def parse_checked(s: str, schema: str) -> object:
        # The decoded trees own their floats until validation finishes. Keep
        # the original tokens local to this call for precise literal comparisons.
        spellings: dict[int, str] = {}

        def remember(raw: str) -> float:
            value = finite_float(raw)
            spellings[id(value)] = raw
            return value

        return parse_checked_json(
            s, schema, lambda text: decode(text, remember), spellings=spellings
        )

    def stringify(v: object) -> str:
        return json_output.stringify(v)

    def get(d: dict, k: str, default=None) -> object:
        if type(k) is not str:
            raise TypeError("json.get: dictionary key requires String")
        return d.get(k, default)

    def set(d: dict, k: str, v: object) -> dict:
        if type(k) is not str:
            raise TypeError("json.set: dictionary key requires String")
        checked_setitem(d, k, v)
        return d

    return {
        "parse": parse,
        "parse_checked": parse_checked,
        "stringify": stringify,
        "get": get,
        "set": set,
    }


def _make_http_module() -> dict:
    """HTTP(S) client with byte limits, verified TLS, and explicit failures.

    Timeout bounds socket inactivity, not DNS lookup or total elapsed response
    time. Redirects require a separate request and capability decision.
    """
    import math
    import urllib.error
    import urllib.parse
    import urllib.request

    class ExplicitRedirects(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise urllib.error.HTTPError(
                req.full_url, code, "Redirect requires an explicit request", headers, fp
            )

    def request(
        method: str, url: str, data: object, timeout: float, max_bytes: int
    ) -> str:
        if not isinstance(url, str):
            raise TypeError("HTTP URL must be a string")
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Only absolute HTTP and HTTPS URLs are supported")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Credentials embedded in HTTP URLs are unsupported")
        if (
            type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or not 0 < timeout <= 60
        ):
            raise ValueError(
                "HTTP timeout must be greater than 0 and at most 60 seconds"
            )
        if type(max_bytes) is not int or not 0 <= max_bytes <= 64 * 1024 * 1024:
            raise ValueError("max_bytes must be an integer from 0 to 67108864")
        encoded = None
        headers = {}
        if method in ("POST", "PUT"):
            # Preserve false/zero/empty-container payloads; only None means no
            # body. Bound the encoded body independently of response limits.
            if data is None:
                encoded = b""
            else:
                stringify: Callable[[object], str] = _make_json_module()["stringify"]
                try:
                    encoded = stringify(data).encode("utf-8")
                except json_output.JsonOutputTooLarge as error:
                    raise ValueError(
                        "HTTP request body exceeds the 1 MiB limit"
                    ) from error
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=encoded, headers=headers, method=method)
        opener = urllib.request.build_opener(ExplicitRedirects())
        charge_network(operations=1)
        try:
            with opener.open(req, timeout=float(timeout)) as response:
                body: bytes = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise ValueError("HTTP response exceeds max_bytes")
                text = body.decode("utf-8")
                charge_network(input_bytes=len(body))
                return text
        except urllib.error.HTTPError as exc:
            exc.close()
            raise

    def get(url: str, timeout: float = 10, max_bytes: int = 1024 * 1024) -> str:
        return request("GET", url, None, timeout, max_bytes)

    def post(
        url: str, data: object = None, timeout: float = 10, max_bytes: int = 1024 * 1024
    ) -> str:
        return request("POST", url, data, timeout, max_bytes)

    def put(
        url: str, data: object = None, timeout: float = 10, max_bytes: int = 1024 * 1024
    ) -> str:
        return request("PUT", url, data, timeout, max_bytes)

    def delete(url: str, timeout: float = 10, max_bytes: int = 1024 * 1024) -> str:
        return request("DELETE", url, None, timeout, max_bytes)

    return {"get": get, "post": post, "put": put, "delete": delete}


def _make_env_module() -> dict:
    """thirst::env — Environment variables."""

    def get(k: str, default: str = "") -> str:
        return os.environ.get(k, default)

    def set(k: str, v: str) -> None:
        os.environ[k] = v

    def all() -> dict:
        return dict(os.environ)

    return {
        "get": get,
        "set": set,
        "all": all,
    }


def _make_process_module() -> dict:
    """Explicit argv execution with bounded captured output and direct-child timeout.

    No implicit shell or batch-file interpretation. This is a process adapter,
    not a sandbox or descendant-process containment mechanism.
    """
    import math
    import shutil
    import subprocess
    import sys

    def available_bytes(pipe) -> int:
        if sys.platform == "win32":
            import ctypes
            import msvcrt
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            peek = kernel.PeekNamedPipe
            peek.argtypes = [
                wintypes.HANDLE,
                wintypes.LPVOID,
                wintypes.DWORD,
                wintypes.LPVOID,
                ctypes.POINTER(wintypes.DWORD),
                wintypes.LPVOID,
            ]
            peek.restype = wintypes.BOOL
            available = wintypes.DWORD()
            if not peek(
                msvcrt.get_osfhandle(pipe.fileno()),
                None,
                0,
                None,
                ctypes.byref(available),
                None,
            ):
                error = ctypes.get_last_error()
                if error == 109:  # ERROR_BROKEN_PIPE: child closed its output.
                    return 0
                raise ctypes.WinError(error)
            return int(available.value)
        import select

        return 65536 if select.select([pipe], [], [], 0)[0] else 0

    def run(
        argv: list[str] | tuple[str, ...],
        timeout: float = 30,
        max_output_bytes: int = 1024 * 1024,
    ) -> str:
        if not isinstance(argv, (list, tuple)) or not argv or len(argv) > 1024:
            raise TypeError(
                "process.run requires a nonempty argv array (at most 1024 arguments); command strings are unsupported"
            )
        if (
            any(not isinstance(arg, str) or "\x00" in arg for arg in argv)
            or not argv[0]
        ):
            raise TypeError("argv entries must be strings without null bytes")
        if sum(len(arg) for arg in argv) > 1024 * 1024:
            raise ValueError("argv exceeds the 1 MiB character limit")
        if (
            type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or not 0 < timeout <= 60
        ):
            raise ValueError(
                "process timeout must be greater than 0 and at most 60 seconds"
            )
        if (
            type(max_output_bytes) is not int
            or not 0 <= max_output_bytes <= 64 * 1024 * 1024
        ):
            raise ValueError("max_output_bytes must be an integer from 0 to 67108864")
        executable = shutil.which(argv[0]) or argv[0]
        if sys.platform == "win32" and executable.lower().endswith((".bat", ".cmd")):
            raise ValueError(
                "Batch files require an explicit shell executable; implicit shell execution is disabled"
            )
        command = [executable, *argv[1:]]
        deadline = time.monotonic() + timeout
        output = bytearray()

        def remaining_time() -> float:
            checkpoint_execution()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(
                    command[:1], timeout, output=bytes(output)
                )
            return remaining

        windows = sys.platform == "win32"
        creation_flags = 0
        if sys.platform == "win32":
            creation_flags = (
                subprocess.CREATE_NO_WINDOW | process_lifecycle.WINDOWS_CREATE_SUSPENDED
            )
        remaining_time()
        process = subprocess.Popen(
            command,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            creationflags=creation_flags,
            start_new_session=not windows,
        )
        pipe = process.stdout
        close_job = None
        try:
            if pipe is None:
                raise RuntimeError("Process output pipe unavailable")
            if sys.platform == "win32":
                close_job = process_lifecycle.assign_windows_job(process.pid)
                process_lifecycle.resume_windows_child(process.pid, remaining_time)
            while True:
                remaining_time()
                eof = False
                available = available_bytes(pipe)
                if available:
                    chunk = os.read(
                        pipe.fileno(),
                        min(available, 65536, max_output_bytes - len(output) + 1),
                    )
                    output.extend(chunk)
                    if len(output) > max_output_bytes:
                        raise ValueError("Process output exceeds max_output_bytes")
                    if chunk:
                        continue
                    eof = True
                exited = (
                    process.poll() is not None
                    if sys.platform == "win32"
                    else process_lifecycle.posix_child_exited(process.pid)
                )
                if exited:
                    # Once the launched process exits and available bytes are
                    # drained, do not wait on inherited descendant pipe handles.
                    if not eof and available_bytes(pipe):
                        continue
                    break
                time.sleep(min(0.005, remaining_time()))
        finally:
            try:
                if sys.platform == "win32":
                    job_closed = False
                    try:
                        if close_job is not None:
                            close_job()
                            job_closed = True
                    finally:
                        if not job_closed and process.poll() is None:
                            process.kill()
                else:
                    # Signal the group before wait() can release the leader's PID.
                    process_lifecycle.terminate_posix_group(process.pid)
            finally:
                try:
                    returncode = process.wait(timeout=1)
                finally:
                    if pipe is not None:
                        pipe.close()
        checkpoint_execution()
        if returncode:
            raise subprocess.CalledProcessError(
                returncode, command[:1], output=bytes(output)
            )
        return output.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")

    def exit(code: int = 0) -> None:
        if type(code) is not int:
            raise TypeError("exit status must be an Int")
        sys.exit(code)

    def args() -> list[str]:
        return list(sys.argv)

    def pid() -> int:
        return os.getpid()

    return {"run": run, "exit": exit, "args": args, "pid": pid}


def _make_log_module() -> dict:
    """thirst::log — Logging utilities."""

    def info(msg: str, *, _emit: Callable[[str], None] | None = None) -> None:
        (_emit or print)(f"[INFO] {msg}")

    def warn(msg: str, *, _emit: Callable[[str], None] | None = None) -> None:
        (_emit or print)(f"[WARN] {msg}")

    def error(msg: str, *, _emit: Callable[[str], None] | None = None) -> None:
        (_emit or print)(f"[ERROR] {msg}")

    def debug(msg: str, *, _emit: Callable[[str], None] | None = None) -> None:
        (_emit or print)(f"[DEBUG] {msg}")

    return {
        "info": info,
        "warn": warn,
        "error": error,
        "debug": debug,
    }


def _make_test_module() -> dict:
    """thirst::test — Testing utilities."""

    def assert_eq(a: object, b: object) -> None:
        if a != b:
            raise AssertionError(f"AssertionError: {a!r} != {b!r}")

    def assert_ne(a: object, b: object) -> None:
        if a == b:
            raise AssertionError(f"AssertionError: {a!r} == {b!r}")

    def assert_true(v: object) -> None:
        if not v:
            raise AssertionError(f"AssertionError: {v!r} is not truthy")

    def assert_raises(fn: Callable[..., Any], *args, **kwargs) -> None:
        from utf.thirsty_lang.execution import ExecutionError
        from utf.thirsty_lang.interpreter import GovernanceViolation

        try:
            fn(*args, **kwargs)
        except (GovernanceViolation, ExecutionError):
            raise
        except Exception:
            return
        raise AssertionError("Expected exception but none raised")

    describe_results = {}

    def describe(name: str, *, _emit: Callable[[str], None] | None = None) -> None:
        describe_results["current"] = name
        (_emit or print)(f"\n  {name}")

    def it(name: str, *, _emit: Callable[[str], None] | None = None) -> None:
        (_emit or print)(f"    ✓ {name}")

    return {
        "assert_eq": assert_eq,
        "assert_ne": assert_ne,
        "assert_true": assert_true,
        "assert_raises": assert_raises,
        "describe": describe,
        "it": it,
    }


def _hashable_guest(value: object) -> None:
    """Restrict collection keys to immutable guest values with stable equality."""
    _visit_collection_key(value, 0, MAX_COLLECTION_KEY_NODES)


def check_native_dictionary_key(value: object) -> None:
    """Bound guest key traversal while preserving native enum and host keys."""
    kind = type(value)
    if kind is tuple or kind is bytes or kind is float or kind is _OrderedSet:
        _visit_collection_key(value, 0, MAX_COLLECTION_KEY_NODES, native=True)


def _visit_collection_key(
    value: object, depth: int, remaining: int, *, native: bool = False
) -> int:
    # Count occurrences, including repeated aliases, before Python hashes a tuple.
    # A small graph of shared tuples can otherwise require exponential work.
    if depth > MAX_COLLECTION_KEY_DEPTH or remaining == 0:
        raise ValueError("Collection key traversal limit exceeded")
    remaining -= 1
    if value is None or type(value) in (bool, int, str):
        return remaining
    if type(value) is bytes:
        for _ in range(0, len(value), COLLECTION_KEY_BYTES_PER_STEP):
            checkpoint_execution(step=True)
        return remaining
    if type(value) is float:
        import math

        if not math.isfinite(value):
            raise ValueError("Collection keys must be finite")
        return remaining
    if isinstance(value, (tuple, _OrderedSet)):
        for child in value:
            checkpoint_execution(step=True)
            remaining = _visit_collection_key(
                child, depth + 1, remaining, native=native
            )
        return remaining
    if native or is_registered_enum_member(value):
        return remaining
    raise TypeError("Collection keys and set members must be immutable guest values")


class _OrderedSet:
    """Immutable set membership with deterministic first-occurrence iteration."""

    __slots__ = ("__values", "__members")

    def __init__(
        self,
        values=(),
        *,
        populate: Callable[[Callable[[Any], None]], None] | None = None,
    ):
        ordered: dict[Any, None] = {}

        def add(value: Any) -> None:
            checkpoint_execution(step=True)
            _hashable_guest(value)
            if value in ordered:
                return
            if len(ordered) >= MAX_SEQUENCE_RESULT_UNITS:
                raise ValueError("Sequence resource limit exceeded")
            charge_sequence_result(1)
            ordered[value] = None

        for value in values:
            add(value)
        # Validate each projected value while its iteration scope is active.
        # Never evaluate later guest effects after an invalid member.
        if populate is not None:
            populate(add)
        self.__values = tuple(ordered)
        self.__members = frozenset(ordered)

    def __iter__(self):
        return iter(self.__values)

    def __len__(self) -> int:
        return len(self.__values)

    def __contains__(self, value: object) -> bool:
        _hashable_guest(value)
        return value in self.__members

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _OrderedSet) and self.__members == other.__members

    def __hash__(self) -> int:
        return hash(self.__members)

    def __repr__(self) -> str:
        return "set(" + repr(list(self.__values)) + ")"


def _collection_items(values: Any, *, units_per_item: int = 1) -> Iterator[Any]:
    """Reserve a fixed-size copy before its first visit, then meter each item."""
    size = len(values)
    if size > MAX_SEQUENCE_RESULT_UNITS:
        raise ValueError("Sequence resource limit exceeded")
    if units_per_item:
        charge_sequence_result(size * units_per_item)
    remaining = size
    for value in values:
        checkpoint_execution(step=True)
        if not remaining:
            raise ValueError("Collection size changed while taking a snapshot")
        remaining -= 1
        yield value
    if remaining:
        raise ValueError("Collection size changed while taking a snapshot")


def _collection_snapshot(values: Any, *, units_per_item: int = 1) -> list[Any]:
    """Fix traversal order before guest effects."""
    return list(_collection_items(values, units_per_item=units_per_item))


def _make_collections_module() -> dict:
    """Validated collections, functional transforms, and explicit binary values.

    Dictionary and set iteration preserves insertion order. Copy operations are
    shallow; tuples and sets prevent structural mutation of those containers.
    """
    import math
    from itertools import chain

    no_initial = object()

    def sequence(value):
        if not isinstance(value, (list, tuple, bytes, _OrderedSet)):
            raise TypeError("Expected a list, tuple, bytes, or ordered set")
        return value

    def mapping(value):
        if not isinstance(value, dict):
            raise TypeError("Expected a dictionary")
        return value

    def callback(fn):
        if not callable(fn):
            raise TypeError("Expected a callable")
        return fn

    def map(fn: Callable[..., Any], values) -> list:
        callback(fn)
        items = _collection_snapshot(sequence(values))
        for index, item in enumerate(items):
            checkpoint_execution(step=True)
            items[index] = fn(item)
        return items

    def filter(fn: Callable[..., Any], values) -> list:
        callback(fn)
        result = []
        for item in _collection_snapshot(sequence(values), units_per_item=0):
            checkpoint_execution(step=True)
            if fn(item):
                charge_sequence_result(1)
                result.append(item)
        return result

    def reduce(fn: Callable[..., Any], values, init: object = no_initial) -> object:
        callback(fn)
        total = init
        for item in _collection_snapshot(sequence(values), units_per_item=0):
            if total is no_initial:
                total = item
            else:
                checkpoint_execution(step=True)
                total = fn(total, item)
        if total is no_initial:
            raise TypeError("reduce() of empty iterable with no initial value")
        return total

    def sort(
        values, reverse: bool = False, key: Callable[..., Any] | None = None
    ) -> list:
        if type(reverse) is not bool:
            raise TypeError("reverse must be a Bool")
        if key is not None:
            callback(key)
        return stable_sort(_collection_snapshot(sequence(values)), reverse, key)

    def unique(values) -> list:
        return list(_OrderedSet(sequence(values)))

    def flatten(values) -> list:
        # Bound visits as well as output: shared empty lists can expand exponentially.
        stack = [(id(values), iter(sequence(values)))]
        active = {id(values)}
        remaining = MAX_SEQUENCE_RESULT_UNITS
        result = []
        while stack:
            parent, items = stack[-1]
            try:
                value = next(items)
            except StopIteration:
                active.remove(parent)
                stack.pop()
                continue
            checkpoint_execution(step=True)
            if not remaining:
                raise ValueError("Flatten traversal limit exceeded")
            remaining -= 1
            if isinstance(value, (list, tuple)):
                if id(value) in active:
                    raise ValueError("Cannot flatten a cyclic sequence")
                active.add(id(value))
                stack.append((id(value), iter(value)))
            else:
                charge_sequence_result(1)
                result.append(value)
        return result

    def zip(*values) -> list:
        if not values:
            return []
        inputs = [sequence(value) for value in values]
        rows = min(len(items) for items in inputs)
        if rows > MAX_SEQUENCE_RESULT_UNITS // len(inputs):
            raise ValueError("Zip cell limit exceeded")
        # Each row occupies one list slot and one tuple slot per input.
        charge_sequence_result(rows * (1 + len(inputs)))
        cursors = [iter(items) for items in inputs]
        result = []
        for _ in range(rows):
            row = []
            for cursor in cursors:
                checkpoint_execution(step=True)
                row.append(next(cursor))
            result.append(tuple(row))
        return result

    def make_dict(pairs=()) -> dict:
        result: dict[Any, Any] = {}
        for pair in sequence(pairs):
            checkpoint_execution(step=True)
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError("Dictionary entries must be key/value pairs")
            key, value = pair
            _hashable_guest(key)
            if key in result:
                raise ValueError(f"Duplicate dictionary key: {key!r}")
            check_dictionary_entry(result, key)
            result[key] = value
        return result

    def keys(value) -> list:
        return _collection_snapshot(mapping(value))

    def values(value) -> list:
        return _collection_snapshot(mapping(value).values())

    def items(value) -> list:
        # Each retained pair also owns two tuple slots.
        return _collection_snapshot(mapping(value).items(), units_per_item=3)

    def has(value, key) -> bool:
        if type(value) is _OrderedSet:
            return key in value
        _hashable_guest(key)
        return key in mapping(value)

    def copy_dictionary(source: dict) -> dict:
        check_dictionary_size(source)
        result = {}
        for key, item in source.items():
            checkpoint_execution(step=True)
            check_native_dictionary_key(key)
            result[key] = item
        return result

    def with_item(value, key, item) -> dict:
        _hashable_guest(key)
        source = mapping(value)
        check_dictionary_entry(source, key)
        result = copy_dictionary(source)
        result[key] = item
        return result

    def merge(left, right, overwrite: bool = False) -> dict:
        if type(overwrite) is not bool:
            raise TypeError("overwrite must be a Bool")
        result = copy_dictionary(mapping(left))
        for key, value in mapping(right).items():
            checkpoint_execution(step=True)
            _hashable_guest(key)
            if not overwrite and key in result:
                raise ValueError(f"Duplicate dictionary key: {key!r}")
            check_dictionary_entry(result, key)
            result[key] = value
        return result

    def make_tuple(value=()) -> tuple:
        return tuple(_collection_items(sequence(value)))

    def make_set(value=()) -> _OrderedSet:
        return _OrderedSet(sequence(value))

    def set_pair(left, right):
        if not isinstance(left, _OrderedSet) or not isinstance(right, _OrderedSet):
            raise TypeError("Set operations require ordered set values")

    def set_union(left, right) -> _OrderedSet:
        set_pair(left, right)
        return _OrderedSet(chain(left, right))

    def select_members(left, right, *, shared: bool):
        for value in left:
            checkpoint_execution(step=True)
            if (value in right) == shared:
                yield value

    def set_intersection(left, right) -> _OrderedSet:
        set_pair(left, right)
        return _OrderedSet(select_members(left, right, shared=True))

    def set_difference(left, right) -> _OrderedSet:
        set_pair(left, right)
        return _OrderedSet(select_members(left, right, shared=False))

    def checked_bytes(value, *, units_per_item: int) -> Iterator[int]:
        for item in _collection_items(sequence(value), units_per_item=units_per_item):
            if type(item) is not int or not 0 <= item <= 255:
                raise ValueError("Bytes require integers from 0 to 255")
            yield item

    def make_bytes(value=()) -> bytes:
        return bytes(checked_bytes(value, units_per_item=1))

    def encode_utf8(value: str) -> bytes:
        if not isinstance(value, str):
            raise TypeError("encode_utf8 requires a String")
        size = 0
        for index, point in enumerate(value):
            checkpoint_execution(step=True)
            code = ord(point)
            if 0xD800 <= code <= 0xDFFF:
                raise UnicodeEncodeError(
                    "utf-8", value, index, index + 1, "surrogates not allowed"
                )
            size += 1 + (code >= 0x80) + (code >= 0x800) + (code >= 0x10000)
            if size > MAX_SEQUENCE_RESULT_UNITS:
                raise ValueError("Sequence resource limit exceeded")
        charge_sequence_result(size)
        # Match the Node host's per-byte copy cost before materializing the result.
        for _ in range(size):
            checkpoint_execution(step=True)
        return value.encode("utf-8")

    def decode_utf8(value) -> str:
        # The input snapshot is private. Only returned text uses result units.
        data = bytes(checked_bytes(value, units_per_item=0))
        decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
        units = 0
        # Bound temporary text even when the caller has no allowance left.
        for start in range(0, len(data), 4096):
            stop = start + 4096
            pending = len(decoder.getstate()[0])
            try:
                part = decoder.decode(data[start:stop], final=stop >= len(data))
            except UnicodeDecodeError as exc:
                offset = start - pending
                raise UnicodeDecodeError(
                    exc.encoding, data, offset + exc.start, offset + exc.end, exc.reason
                ) from None
            units += len(part.encode("utf-16-le")) // 2
        charge_sequence_result(units)
        return data.decode("utf-8", errors="strict")

    def to_list(value) -> list:
        return _collection_snapshot(sequence(value))

    def kind(value: object) -> str:
        names = {
            type(None): "none",
            bool: "bool",
            int: "int",
            float: "float",
            str: "string",
            list: "list",
            dict: "dict",
            tuple: "tuple",
            bytes: "bytes",
            _OrderedSet: "set",
            decimal_value.DecimalValue: "decimal",
        }
        return names.get(type(value), "function" if callable(value) else "object")

    def group_by(fn: Callable[..., Any], value) -> dict:
        callback(fn)
        groups: dict[Any, list] = {}
        for item in _collection_snapshot(sequence(value)):
            checkpoint_execution(step=True)
            key = fn(item)
            _hashable_guest(key)
            check_dictionary_entry(groups, key)
            groups.setdefault(key, []).append(item)
        return groups

    def sum(value) -> int | float:
        result: int | float = 0
        for item in sequence(value):
            checkpoint_execution(step=True)
            if type(item) not in (int, float):
                raise TypeError("sum requires finite Int or Float values")
            if type(item) is float and not math.isfinite(item):
                raise ValueError("sum requires finite numbers")
            check_integer_arithmetic(result, item)
            result += item
            check_integer_arithmetic(result)
            if isinstance(result, float) and not math.isfinite(result):
                raise ValueError("sum produced a non-finite result")
        return result

    return {
        "map": map,
        "filter": filter,
        "reduce": reduce,
        "sort": sort,
        "unique": unique,
        "flatten": flatten,
        "zip": zip,
        "dict": make_dict,
        "keys": keys,
        "values": values,
        "items": items,
        "has": has,
        "with_item": with_item,
        "merge": merge,
        "tuple": make_tuple,
        "set": make_set,
        "set_union": set_union,
        "set_intersection": set_intersection,
        "set_difference": set_difference,
        "bytes": make_bytes,
        "encode_utf8": encode_utf8,
        "decode_utf8": decode_utf8,
        "to_list": to_list,
        "kind": kind,
        "group_by": group_by,
        "sum": sum,
    }


def _make_net_module() -> dict:
    """Bounded TCP/UDP sockets with opaque handles and explicit lifecycle.

    Addresses must be numeric IPv4/IPv6 literals: hostname resolution is not
    claimed to obey socket deadlines. Receive returns a list of byte integers,
    preserving arbitrary binary data and split UTF-8 sequences. Sent counts
    report local transport acceptance, never remote application completion.
    """
    import ipaddress
    import math
    import socket
    import threading
    from contextlib import contextmanager

    sockets: dict[str, tuple[socket.socket, str, Any, float]] = {}
    registry_lock = threading.RLock()
    max_transfer = 1024 * 1024
    max_datagram = 65507

    def bounded_int(value: int, minimum: int, maximum: int, label: str) -> int:
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{label} must be an integer from {minimum} to {maximum}")
        return value

    def address(host: str, port: int, *, binding: bool = False):
        if not isinstance(host, str):
            raise TypeError("host must be a numeric IP address string")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError(
                "Numeric IPv4/IPv6 addresses are required; hostname resolution is unavailable"
            ) from exc
        bounded_int(port, 0 if binding else 1, 65535, "port")
        return socket.AF_INET6 if ip.version == 6 else socket.AF_INET, (str(ip), port)

    def deadline(timeout: float) -> float:
        if (
            type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or not 0 < timeout <= 60
        ):
            raise ValueError(
                "timeout must be a finite number greater than 0 and at most 60 seconds"
            )
        return float(timeout)

    def payload(data: str | list[int] | bytes, maximum: int = max_transfer) -> bytes:
        if isinstance(data, str):
            # Check characters first to reject clearly oversized inputs before
            # allocating a potentially larger UTF-8 representation.
            if len(data) > maximum:
                raise ValueError("Network payload exceeds transfer limit")
            encoded = data.encode("utf-8")
        elif isinstance(data, bytes):
            encoded = data
        elif isinstance(data, list):
            if len(data) > maximum:
                raise ValueError("Network payload exceeds transfer limit")
            if any(type(value) is not int or not 0 <= value <= 255 for value in data):
                raise ValueError("Byte arrays must contain integers from 0 to 255")
            encoded = bytes(data)
        else:
            raise TypeError(
                "Network payload must be UTF-8 text, bytes, or a list of bytes"
            )
        if len(encoded) > maximum:
            raise ValueError("Network payload exceeds transfer limit")
        return encoded

    def register(sock: socket.socket, kind: str) -> str:
        seconds = sock.gettimeout()
        if seconds is None:
            raise ValueError("Network handles require an explicit timeout")
        with registry_lock:
            if len(sockets) >= 256:
                sock.close()
                raise OSError("Network handle limit (256) reached")
            handle = "net_" + secrets.token_hex(32)
            sockets[handle] = (sock, kind, threading.RLock(), seconds)
            return handle

    def lookup(handle: str, kind: str):
        if not isinstance(handle, str):
            raise TypeError("Network handle must be a string")
        with registry_lock:
            record = sockets.get(handle)
        if record is None:
            raise ValueError("Unknown or closed network handle")
        if record[1] != kind:
            raise ValueError(f"Operation requires a {kind} handle")
        return record

    @contextmanager
    def operation(handle: str, kind: str):
        sock, _, lock, seconds = lookup(handle, kind)
        start = time.monotonic()
        if not lock.acquire(timeout=seconds):
            raise TimeoutError("Network operation timed out waiting for its handle")
        try:
            remaining = seconds - (time.monotonic() - start)
            if remaining <= 0:
                raise TimeoutError("Network operation deadline expired")
            if sock.fileno() < 0:
                raise ValueError("Unknown or closed network handle")
            sock.settimeout(remaining)
            yield sock, seconds
        finally:
            if sock.fileno() >= 0:
                sock.settimeout(seconds)
            lock.release()

    def tcp_connect(host: str, port: int, timeout: float = 10) -> dict:
        family, endpoint = address(host, port)
        seconds = deadline(timeout)
        charge_network(operations=1)
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(seconds)
            sock.connect(endpoint)
            handle = register(sock, "tcp")
        except BaseException:
            sock.close()
            raise
        return {
            "type": "tcp",
            "host": endpoint[0],
            "port": port,
            "connected": True,
            "handle": handle,
        }

    def tcp_listen(
        port: int, host: str = "127.0.0.1", backlog: int = 16, timeout: float = 10
    ) -> dict:
        family, endpoint = address(host, port, binding=True)
        seconds = deadline(timeout)
        bounded_int(backlog, 1, 128, "backlog")
        charge_network(operations=1)
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(seconds)
            sock.bind(endpoint)
            sock.listen(backlog)
            handle = register(sock, "listener")
        except BaseException:
            sock.close()
            raise
        return {
            "type": "tcp_listener",
            "host": endpoint[0],
            "port": sock.getsockname()[1],
            "listening": True,
            "handle": handle,
        }

    def tcp_accept(handle: str) -> dict:
        with operation(handle, "listener") as (listener, seconds):
            charge_network(operations=1)
            accepted, peer = listener.accept()
            try:
                accepted.settimeout(seconds)
                child = register(accepted, "tcp")
            except BaseException:
                accepted.close()
                raise
        return {
            "type": "tcp",
            "host": peer[0],
            "port": peer[1],
            "connected": True,
            "handle": child,
        }

    def tcp_send(handle: str, data: str | list[int] | bytes) -> dict:
        encoded = payload(data)
        with operation(handle, "tcp") as (sock, _):
            charge_network(operations=1)
            sock.sendall(encoded)
        return {"sent": len(encoded)}

    def tcp_receive(handle: str, max_bytes: int = 65536) -> dict:
        bounded_int(max_bytes, 1, max_transfer, "max_bytes")
        with operation(handle, "tcp") as (sock, _):
            charge_network(operations=1)
            data = sock.recv(max_bytes)
        charge_network(input_bytes=len(data))
        return {"data": list(data), "received": len(data), "eof": not data}

    def udp_bind(port: int, host: str = "127.0.0.1", timeout: float = 10) -> dict:
        family, endpoint = address(host, port, binding=True)
        seconds = deadline(timeout)
        charge_network(operations=1)
        sock = socket.socket(family, socket.SOCK_DGRAM)
        try:
            sock.settimeout(seconds)
            sock.bind(endpoint)
            handle = register(sock, "udp")
        except BaseException:
            sock.close()
            raise
        return {
            "type": "udp_listener",
            "host": endpoint[0],
            "port": sock.getsockname()[1],
            "listening": True,
            "handle": handle,
        }

    def udp_send(
        host: str, port: int, data: str | list[int] | bytes, timeout: float = 10
    ) -> dict:
        family, endpoint = address(host, port)
        seconds = deadline(timeout)
        encoded = payload(data, max_datagram)
        charge_network(operations=1)
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.settimeout(seconds)
            sent = sock.sendto(encoded, endpoint)
        return {"type": "udp", "host": endpoint[0], "port": port, "sent": sent}

    def udp_receive(handle: str, max_bytes: int = max_datagram) -> dict:
        bounded_int(max_bytes, 1, max_datagram, "max_bytes")
        with operation(handle, "udp") as (sock, _):
            charge_network(operations=1)
            # One extra byte detects truncation instead of returning incomplete
            # data as a successful full datagram. Windows may raise WSAEMSGSIZE.
            data, peer = sock.recvfrom(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("UDP datagram exceeds max_bytes; datagram discarded")
        charge_network(input_bytes=len(data))
        return {
            "data": list(data),
            "received": len(data),
            "host": peer[0],
            "port": peer[1],
        }

    def close(handle: str) -> bool:
        if not isinstance(handle, str):
            raise TypeError("Network handle must be a string")
        with registry_lock:
            record = sockets.get(handle)
        if record is None:
            return False
        sock, kind, lock, seconds = record
        if not lock.acquire(timeout=seconds):
            raise TimeoutError(
                "Closing network handle timed out waiting for active operation"
            )
        try:
            with registry_lock:
                if sockets.pop(handle, None) is None:
                    return False
            sock.close()
            return True
        finally:
            lock.release()

    return {
        "tcp_connect": tcp_connect,
        "tcp_listen": tcp_listen,
        "tcp_accept": tcp_accept,
        "tcp_send": tcp_send,
        "tcp_receive": tcp_receive,
        "udp_send": udp_send,
        "udp_bind": udp_bind,
        "udp_receive": udp_receive,
        "close": close,
    }


def _make_sqlite_module() -> dict:
    """thirst::sqlite — SQLite database operations (built-in sqlite3)."""
    import sqlite3
    import threading

    from utf.thirsty_lang.sqlite_snapshot import authorizer, query_snapshot

    _connections: dict[str, tuple[sqlite3.Connection, Any]] = {}
    _registry_lock = threading.RLock()

    def connection(conn_id: str):
        with _registry_lock:
            record = _connections.get(conn_id)
        if record is None:
            raise ValueError(f"Connection not found: {conn_id}")
        return record

    def connect(path: str) -> str:
        conn_id = "sqlite_" + secrets.token_hex(32)
        # No statement cache: authorizers must run for every operation even if
        # identical SQL was previously compiled with broader permissions.
        conn = sqlite3.connect(path, check_same_thread=False, cached_statements=0)
        conn.set_authorizer(authorizer(False))
        with _registry_lock:
            _connections[conn_id] = (conn, threading.RLock())
        return conn_id

    def query(conn_id: str, sql: str, params: list | dict | tuple = ()) -> list:
        conn, lock = connection(conn_id)
        with lock:
            # The lock covers preparation AND stepping/fetching; another call
            # cannot restore write permissions while a query is still running.
            conn.set_authorizer(authorizer(True))
            try:
                cursor = conn.execute(sql, params)
                columns = (
                    [desc[0] for desc in cursor.description]
                    if cursor.description
                    else []
                )
                return [
                    dict(zip(columns, row, strict=True)) for row in cursor.fetchall()
                ]
            finally:
                conn.set_authorizer(authorizer(False))

    def execute(conn_id: str, sql: str, params: list | dict | tuple = ()) -> dict:
        conn, lock = connection(conn_id)
        with lock:
            try:
                cursor = conn.execute(sql, params)
                conn.commit()
                return {"rows_affected": cursor.rowcount}
            except Exception:
                conn.rollback()
                raise

    def close(conn_id: str) -> bool:
        with _registry_lock:
            record = _connections.pop(conn_id, None)
        if record:
            conn, lock = record
            with lock:
                conn.close()
            return True
        return False

    return {
        "connect": connect,
        "query": query,
        "execute": execute,
        "close": close,
        "query_snapshot": query_snapshot,
    }


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key: {key}")
        check_dictionary_entry(result, key)
        result[key] = value
    return result


def _make_yaml_module() -> dict:
    """A strict YAML 1.2 subset: JSON or a flat scalar mapping.

    Nested block YAML, tags, anchors, aliases, folded strings, and ambiguous
    scalars are rejected. dump emits JSON, which is a YAML 1.2 subset.
    """
    import math
    import re

    def scalar(value: str) -> object:
        if value.startswith('"'):
            parsed = json.loads(value)
            if not isinstance(parsed, str):
                raise ValueError("Expected a quoted YAML string")
            return parsed
        if value.startswith("'"):
            if not re.fullmatch(r"'(?:[^']|'')*'", value):
                raise ValueError("Invalid YAML quoted string")
            return value[1:-1].replace("''", "'")
        if value in ("true", "false", "null", "~"):
            return {"true": True, "false": False, "null": None, "~": None}[value]
        if re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value):
            number = json.loads(value)
            if isinstance(number, float) and not math.isfinite(number):
                raise ValueError("Non-finite YAML number")
            return number
        if not value or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9 ./-]*", value):
            raise ValueError("Unsupported or ambiguous YAML scalar; use quoted JSON")
        return value

    def finite_float(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("Non-finite YAML number")
        return result

    def reject_constant(value: str) -> object:
        raise ValueError(f"Unsupported YAML constant: {value}")

    def parse(s: str) -> object:
        stripped = s.strip()
        if stripped and (
            stripped[0] in '{["-0123456789' or stripped in ("true", "false", "null")
        ):
            return json.loads(
                stripped,
                object_pairs_hook=_unique_json_object,
                parse_constant=reject_constant,
                parse_float=finite_float,
            )
        result: dict[str, Any] = {}
        for line in s.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line[0].isspace() or ": " not in line:
                raise ValueError("Only flat YAML scalar mappings or JSON are supported")
            key, value = line.split(": ", 1)
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9-]*", key):
                raise ValueError("Unsupported YAML key; use JSON for complex keys")
            if key in result:
                raise ValueError(f"Duplicate key: {key}")
            check_dictionary_entry(result, key)
            result[key] = scalar(value.strip())
        return result

    def dump(v: object) -> str:
        def validate(value: object) -> None:
            if isinstance(value, dict):
                if any(not isinstance(key, str) for key in value):
                    raise TypeError("YAML JSON subset requires string mapping keys")
                for item in value.values():
                    validate(item)
            elif isinstance(value, list):
                for item in value:
                    validate(item)
            elif value is not None and type(value) not in (str, int, float, bool):
                raise TypeError("Unsupported YAML value")

        validate(v)
        return json.dumps(v, ensure_ascii=False, allow_nan=False)

    return {"parse": parse, "dump": dump}


def dump_toml(data: dict) -> str:
    """Serialize TOML values with explicit rejection of unsupported types."""
    import re
    import tomllib
    from datetime import date
    from datetime import time as datetime_time

    def key(value: str) -> str:
        if not isinstance(value, str):
            raise TypeError("TOML keys must be strings")
        return (
            value
            if re.fullmatch(r"[A-Za-z0-9_-]+", value)
            else json.dumps(value, ensure_ascii=False)
        )

    def scalar(value: object) -> str:
        if isinstance(value, str):
            return json.dumps(value, ensure_ascii=False)
        if type(value) is bool:
            return "true" if value else "false"
        if type(value) in (int, float):
            return repr(value)
        if isinstance(value, (datetime, date, datetime_time)):
            return value.isoformat()
        if isinstance(value, list):
            return "[" + ", ".join(scalar(item) for item in value) + "]"
        if isinstance(value, dict):
            return (
                "{ "
                + ", ".join(f"{key(k)} = {scalar(v)}" for k, v in value.items())
                + " }"
            )
        raise TypeError(f"TOML cannot represent {type(value).__name__}")

    lines: list[str] = []

    def table(value: dict, path: tuple[str, ...]) -> None:
        if path:
            lines.append("[" + ".".join(key(part) for part in path) + "]")
        for name, item in value.items():
            if not isinstance(item, dict):
                lines.append(f"{key(name)} = {scalar(item)}")
        for name, item in value.items():
            if isinstance(item, dict):
                table(item, (*path, name))

    if not isinstance(data, dict):
        raise TypeError("TOML document must be a mapping")
    table(data, ())
    result = "\n".join(lines)
    tomllib.loads(result)  # Never return a malformed document.
    return result


def _make_tscgb_module() -> dict:
    """thirst::tscgb — Verified, single-frame UTF-8 encoding and decoding."""
    from utf.tscg_b import core

    def step() -> None:
        checkpoint_execution(step=True)

    def encode(text: str) -> bytes:
        payload = core._text_payload(text)
        _charge_scan(len(text))
        charge_sequence_result(core.MIN_FRAME_SIZE + len(payload))
        _charge_scan(core.HEADER_SIZE + len(payload))
        return core._pack_payload(payload, core.FLAG_NONE)

    def decode(data: bytes | list[int]) -> str:
        text = core._decode_text(data, step)
        charge_sequence_result(text_tools.utf16_units(text))
        return text

    return {"encode": encode, "decode": decode}


def _make_toml_module() -> dict:
    """thirst::toml — Standard TOML parsing and strict serialization."""
    import tomllib

    def parse(s: str, *, parse_float: Callable[[str], Any] = float) -> dict:
        result = tomllib.loads(s, parse_float=parse_float)
        # Visit nested tables and arrays without copying the decoded tree.
        pending: list[Iterator[object]] = [iter((result,))]
        while pending:
            try:
                value = next(pending[-1])
            except StopIteration:
                pending.pop()
                continue
            if type(value) is dict:
                check_dictionary_size(value)
                pending.append(iter(value.values()))
            elif type(value) is list:
                pending.append(iter(value))
        return result

    return {"parse": parse, "dump": dump_toml}


# ============================================================
# Module Registry
# ============================================================

STDLIB_MODULES = {
    RANGE_MODULE: lambda: {"between": RangeValue},
    UNFOLD_MODULE: lambda: {"unfold": unfold, "take": take, "map": map_items, "filter": filter_items},
    decimal_value.MODULE: decimal_value.exports,
    decimal_statistics.MODULE: decimal_statistics.exports,
    text_tools.TEXT_MODULE: _make_text_module,
    grapheme_tools.MODULE: _make_grapheme_module,
    casing_tools.MODULE: casing_tools.exports,
    binary_codec.MODULE: lambda: {
        "encode_int": binary_codec.encode_int,
        "decode_int": binary_codec.decode_int,
    },
    "thirst::time": _make_time_module,
    timezone_tools.MODULE: timezone_tools.exports,
    url_tools.MODULE: url_tools.exports,
    dns_tools.MODULE: dns_tools.exports,
    async_dns.MODULE: async_dns.exports,
    async_https.MODULE: async_https.exports,
    https_tools.MODULE: https_tools.exports,
    https_stream.MODULE: https_stream.exports,
    task_operations.MODULE: task_operations.exports,
    "thirst::crypto": _make_crypto_module,
    RESERVOIR_MODULE: _make_reservoir_module,
    "thirst::fs": _make_fs_module,
    FILE_CHUNKS_MODULE: lambda: {"read": read_chunk},
    FILE_LINES_MODULE: lambda: {"read": read_lines},
    "thirst::path": _make_path_module,
    "thirst::json": _make_json_module,
    csv_codec.MODULE: lambda: {
        "parse": csv_codec.parse,
        "stringify": csv_codec.stringify,
    },
    "thirst::http": _make_http_module,
    "thirst::env": _make_env_module,
    "thirst::process": _make_process_module,
    "thirst::log": _make_log_module,
    "thirst::test": _make_test_module,
    "thirst::collections": _make_collections_module,
    "thirst::net": _make_net_module,
    "thirst::sqlite": _make_sqlite_module,
    "thirst::yaml": _make_yaml_module,
    "thirst::toml": _make_toml_module,
    "thirst::tscgb": _make_tscgb_module,
}


# ============================================================
# Builtin Functions
# ============================================================


def _list_push(values: list, value: object) -> int:
    if not isinstance(values, list):
        raise TypeError("push requires a list")
    return checked_append(values, value, max_items=MAX_SEQUENCE_RESULT_UNITS)


def _list_pop(values: list) -> object:
    if not isinstance(values, list):
        raise TypeError("pop requires a list")
    return checked_removal(values, lambda: values.pop() if values else None)


def _list_flood(values: list, value: object) -> list:
    _list_push(values, value)
    return values


def _evaporate_value(wrapper):
    return checked_removal(wrapper, lambda: wrapper.pop("value", None))


def _unsupported_builtin(*args: object) -> object:
    raise NotImplementedError(
        "This reserved transformation has no defined implementation"
    )


def _charge_scan(size: int) -> None:
    for _ in range(0, size, COLLECTION_KEY_BYTES_PER_STEP):
        checkpoint_execution(step=True)


def collection_contains(value: Any, item: Any) -> bool:
    """Search native values or a managed producer under the caller's budget."""
    if type(value) is RangeValue or type(value) is _OrderedSet:
        return item in value
    if type(value) is dict:
        check_native_dictionary_key(item)
        return item in value
    if type(value) is str:
        if type(item) is not str:
            raise TypeError("String membership requires a String")
        _charge_scan(len(value))
        _charge_scan(len(item))
        return item in value
    if type(value) is bytes:
        if type(item) is bytes:
            _charge_scan(len(item))
        elif type(item) is int or type(item) is bool:
            if not 0 <= item <= 255:
                raise ValueError("Bytes require integers from 0 to 255")
        else:
            raise TypeError("Bytes membership requires a byte or Bytes")
        _charge_scan(len(value))
        return item in value
    with managed_iteration(value) as cursor:
        for candidate in cursor:
            checkpoint_execution(step=True)
            # Preserve object identity for non-text values. String scans have
            # the same cost even when a host happens to intern the operand.
            if candidate is item and type(candidate) is not str:
                return True
            if compare_values(candidate, item, operator.eq):
                return True
    return False


def collection_get(value: object, index: object) -> object:
    """Apply the same key guards and text budget to get and bracket reads."""
    if type(value) is dict:
        check_native_dictionary_key(index)
    elif type(value) is str and type(index) is int:
        # Count from the end for negative indices.
        # Clamp before charging so even an enormous miss costs at most one scan.
        distance = index + 1 if index >= 0 else -index
        _charge_scan(min(distance, len(value)))
    return get_index(value, index)


def _collection_length(value: Any) -> int:
    if type(value) is str:
        _charge_scan(len(value))
    # Python len() cannot represent the cardinality of a very large range.
    return value.length if type(value) is RangeValue else len(value)


def _absolute_value(value: Any, /) -> int | float | decimal_value.DecimalValue:
    if type(value) is int:
        check_integer_arithmetic(value)
        return abs(value)
    if type(value) is float:
        return abs(value)
    if type(value) is decimal_value.DecimalValue:
        return -value if value.coefficient < 0 else value
    raise TypeError("abs requires Int, Float or Decimal")


_ORDERED_TYPES = (int, float, decimal_value.DecimalValue, str, list, tuple, bytes)


def _extreme(values: tuple[Any, ...], *, maximum: bool) -> Any:
    """Choose an existing argument, preserving identity and the first tie."""
    if not values:
        raise ValueError("min and max require at least one argument")
    better = operator.gt if maximum else operator.lt
    best = values[0]
    for index in range(1, len(values)):
        checkpoint_execution(step=True)
        candidate = values[index]
        if type(candidate) not in _ORDERED_TYPES or type(best) not in _ORDERED_TYPES:
            raise TypeError("min and max require ordered arguments")
        if compare_values(candidate, best, better):
            best = candidate
    return best


BUILTINS: dict[str, Callable[..., Any]] = {
    "length": _collection_length,
    "contains": collection_contains,
    "split": text_tools.split_fields,
    "abs": _absolute_value,
    "min": lambda *args: _extreme(args, maximum=False),
    "max": lambda *args: _extreme(args, maximum=True),
    "push": _list_push,
    "pop": _list_pop,
    "size": _collection_length,
    "get": collection_get,
    "flood": _list_flood,
    "condense": lambda q: q.get("value"),
    "evaporate": _evaporate_value,
    "strain": _unsupported_builtin,
    "transmute": _unsupported_builtin,
    "distill": _unsupported_builtin,
}


# ============================================================
# Lockfile-aware Module Resolution
# ============================================================


def load_lockfile(cwd: str = ".") -> dict[str, Any]:
    """
    Load and parse thirsty.lock from the given directory.
    Returns the lockfile dict, or an empty dict if not found or malformed.
    """
    lock_path = os.path.join(cwd, "thirsty.lock")
    if not os.path.exists(lock_path):
        return {}
    try:
        with open(lock_path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


class LockedImports:
    """A project-local, content-bound import context for one execution.

    The lockfile itself is trusted project configuration, not a signature. A
    caller must read through this context immediately before parsing so checked
    bytes are the bytes executed. Files outside its inventory are rejected.
    """

    def __init__(self, project_root: str = "."):
        from utf.thirsty_lang.package_manager import PackageManager

        self.root = Path(project_root).resolve()
        manager = PackageManager(str(self.root))
        try:
            self.lock = manager.parse_lock()
            if not self.lock:
                raise ValueError("thirsty.lock not found or empty")
            violations = manager.verify_integrity()
            if violations:
                names = ", ".join(str(item["name"]) for item in violations)
                raise ValueError(
                    f"integrity check failed: {names}; regenerate thirsty.lock"
                )
            self.catalog = manager.verified_catalog
            self.fingerprint = self._inventory_fingerprint()
        except (OSError, ValueError, TypeError) as exc:
            raise ImportError(f"Lockfile check failed: {exc}") from exc

    def _inventory_fingerprint(self) -> str:
        from utf.thirsty_lang.package_manager import content_integrity

        serialized = json.dumps(
            self.lock, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        return content_integrity(serialized.encode("utf-8"))

    def verified_fingerprint(self) -> str:
        """Reject edits to the active inventory, including transitive dependencies."""
        try:
            current = self._inventory_fingerprint()
        except (TypeError, ValueError, RecursionError, OverflowError) as exc:
            raise ImportError("Invalid active lock inventory") from exc
        if current != self.fingerprint:
            raise ImportError("Verified lock inventory changed")
        return current

    def package_source(self, requester: Path | None, name: str) -> Path:
        if self.catalog is None:
            raise ImportError("Package imports require a verified registry lock")
        parts = (
            requester.relative_to(self.root).parts if requester is not None else None
        )
        return self.root.joinpath(*self.catalog.import_parts(parts, name))

    def check_source_route(self, requester: Path | None, target: Path) -> None:
        """Keep catalog sources on their declared package-import edges."""
        if self.catalog is None:
            return
        for path in (requester, target):
            if (
                path is not None
                and path.is_relative_to(self.root)
                and self.catalog.is_reserved(path.relative_to(self.root).parts)
            ):
                raise ImportError("Catalog sources require a declared pkg:: import")

    def source_integrity(self, candidate: Path) -> str:
        """Look up the recorded digest for an already canonical source path."""
        if not candidate.is_relative_to(self.root):
            raise ImportError("Locked import escapes project root")
        name = candidate.relative_to(self.root).as_posix()
        expected = self.lock["sources"].get(name)
        if not isinstance(expected, str):
            raise ImportError(f"Source '{name}' is not in thirsty.lock")
        return expected

    def read_source(
        self, path: str | Path, *, budget: SourceImportBudget | None = None
    ) -> str:
        from utf.thirsty_lang.package_manager import content_integrity

        candidate = (self.root / path).resolve()
        self.check_source_route(None, candidate)
        expected = self.source_integrity(candidate)
        name = candidate.relative_to(self.root).as_posix()
        try:
            content = read_source_bytes(candidate, budget=budget)
            if content_integrity(content) != expected:
                raise ImportError(f"Lockfile integrity check failed: '{name}' changed")
            return normalize_source(content.decode("utf-8"))
        except SourceImportLimitError:
            raise
        except (OSError, UnicodeError, SourceLimitError) as exc:
            raise ImportError(f"Cannot read locked source '{name}': {exc}") from exc

    def verify_stdlib(self, path_str: str) -> None:
        from utf.thirsty_lang.package_manager import runtime_integrity

        if path_str not in STDLIB_MODULES:
            raise ImportError(f"Module not found: {path_str}")
        if self.lock["runtime_integrity"] != runtime_integrity():
            raise ImportError(
                "Lockfile integrity check failed: bundled runtime changed"
            )


def read_guarded_source(
    path: Path,
    expected_digest: str | None,
    *,
    budget: SourceImportBudget | None = None,
) -> str:
    """Read one authorized source and check its bytes against the lock digest."""
    from utf.thirsty_lang.js_input import open_canonical_input
    from utf.thirsty_lang.package_manager import content_integrity

    with open_canonical_input(str(path)) as stream:
        content = read_source_stream(stream, budget=budget)
    if expected_digest is not None and content_integrity(content) != expected_digest:
        raise ImportError(f"Lockfile integrity check failed: '{path.name}' changed")
    return normalize_source(content.decode("utf-8"))


def check_lock_integrity(dep_name: str, dep_version: str, lock: dict) -> bool:
    """Verify a named dependency's content using the current project root."""
    from utf.thirsty_lang.package_manager import PackageManager

    manager = PackageManager()
    manager.lock = lock
    if manager.verify_integrity():
        return False
    entry = lock.get("dependencies", {}).get(dep_name)
    return isinstance(entry, dict) and (
        dep_version in ("*", "") or entry.get("version") == dep_version
    )


# ============================================================
# Public API
# ============================================================


def resolve_import(path_str: str, locked: bool = False) -> object:
    """
    Resolve an import path string to a module object.
    Handles 'thirst::module' syntax for stdlib modules.
    When locked=True, verifies the content lock before resolving and carries
    the lock context through transitive source imports.
    """
    lock_context = LockedImports(".") if locked else None
    if lock_context and path_str.startswith("thirst::"):
        lock_context.verify_stdlib(path_str)

    # Check cache first
    if path_str in ModuleCache and not (locked and path_str.endswith(".thirsty")):
        return ModuleCache[path_str]

    # Check stdlib modules
    if path_str in STDLIB_MODULES:
        module = STDLIB_MODULES[path_str]()
        ModuleCache[path_str] = module
        return module

    # A 'thirst::' path not matched in STDLIB_MODULES above is an unknown module.
    if path_str.startswith("thirst::"):
        raise ImportError(f"Module not found: {path_str}")

    # Try to load from a .thirsty source file: parse, interpret, and expose its
    # top-level bindings (functions and `drink` values) as a module dict — the
    # same shape stdlib modules use, so `import "x.thirsty" as m; m.fn(...)`
    # works through the interpreter's dict member access.
    if path_str.endswith(".thirsty"):
        if not os.path.exists(path_str):
            raise ImportError(f"File not found: {path_str}")
        # Lazy imports: the interpreter imports this module at top level.
        from utf.thirsty_lang.checker import check_ast
        from utf.thirsty_lang.interpreter import Interpreter, _ImportedSource
        from utf.thirsty_lang.lexer import Lexer
        from utf.thirsty_lang.parser import Parser

        entry = Path(path_str).resolve()
        if lock_context:
            source = lock_context.read_source(entry)
        else:
            source = read_source_text(path_str)
        lexer = Lexer(source)
        tokens = lexer.lex()
        if lexer.errors:
            raise ImportError(f"Failed to import '{path_str}': {lexer.errors[0]}")
        parser = Parser(tokens)
        ast = parser.parse()
        if parser.errors:
            raise ImportError(f"Failed to import '{path_str}': {parser.errors[0]}")
        diagnostics = check_ast(ast)
        if diagnostics:
            raise ImportError(
                f"Failed to import '{path_str}': {diagnostics[0].format()}"
            )
        interp = Interpreter()
        interp.source_directory = entry.parent
        if lock_context:
            if lock_context.catalog is not None:
                interp._import_stack = (entry,)
            interp.set_locked(lock_context)
        interp._imported_source = _ImportedSource.capture(
            entry, ((interp._restrictions, lock_context),)
        )
        baseline = set(interp.env.vars)  # builtins to exclude from the module
        interp.interpret(ast)
        module = {
            name: value
            for name, value in interp.env.vars.items()
            if name not in baseline
        }
        ModuleCache[path_str] = module
        return module

    raise ImportError(f"Module not found: {path_str}")


def get_builtin(name: str) -> Callable[..., Any]:
    """Get a builtin function by name."""
    if name in BUILTINS:
        return BUILTINS[name]
    raise KeyError(f"Builtin not found: {name}")


def list_stdlib_modules() -> list[str]:
    """List all available stdlib module paths."""
    return sorted(STDLIB_MODULES.keys())


def list_builtins() -> list[str]:
    """List all builtin function names."""
    return sorted(BUILTINS.keys())

"""Verify stdin protocols across the actual reference and Node launchers."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from utf.thirsty_lang import stdin_input
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.js_stdin import _BOOTSTRAP
from utf.thirsty_lang.stdin_input import STDIN_LINE_LIMIT

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch, write

READ = 'when action == "read" and target == "stdin" => ALLOW\n'
WRITE = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"
HOSTS = ("run", "run-js")


def invoke(host, path, policy, *options, **input_stream):
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.thirsty_lang.cli",
            host,
            str(path),
            "--policy",
            str(policy),
            "--authority",
            "stdin-test",
            *options,
        ],
        cwd=path.parent,
        capture_output=True,
        timeout=60,
        **input_stream,
    )


def assert_result(result, code, output):
    assert (result.returncode, result.stdout.replace(b"\r\n", b"\n")) == (
        code,
        output,
    ), result.stderr


def test_portable_sip_consumes_one_line_at_a_time_and_covers_eof(tmp_path):
    source = """glass read_line() -> String effects [read "stdin"] {
    drink mut value: String
    sip value
}
pour read_line()
pour read_line()
pour read_line()
spillage { read_line(); pour "unexpected" }
error { pour "eof" }
"""
    path, artifact, policy = compile_program(tmp_path, source, READ + WRITE + DENY)
    for host, entry in zip(HOSTS, (path, artifact), strict=True):
        result = invoke(host, entry, policy, input="\nΔ🚰\r\nlast".encode())
        assert_result(result, 0, "\nΔ🚰\nlast\neof\n".encode())
    manifest = json.loads(
        path.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    assert {"action": "read", "target": "stdin"} in manifest["build"][
        "supported_effects"
    ]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("allowed_first", [False, True])
def test_denied_line_remains_in_the_pipe(tmp_path, host, allowed_first):
    source = (
        """glass read_line() -> String effects [read "stdin"] {
    drink mut value: String
    sip value
}
glass restricted(callback) effects [] { callback() }
pour read_line()
spillage { restricted(read_line) } error { pour "caught" }
pour "continued"
"""
        if allowed_first
        else """drink mut value = "reserved"
spillage { sip value } error { pour "caught" }
pour value
"""
    )
    rules = (READ if allowed_first else "") + WRITE + DENY
    path, artifact, policy = compile_program(tmp_path, source, rules)
    data = b"first\nsecond\n" if allowed_first else b"untouched\n"
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as feed:
            feed.write(data)
        result = invoke(host, path if host == "run" else artifact, policy, stdin=reader)
        assert_result(result, 2, b"first\n" if allowed_first else b"")
        assert b"governance denied" in result.stderr.lower()
        assert os.read(reader, 128) == (b"second\n" if allowed_first else data)
    finally:
        os.close(reader)


@pytest.mark.parametrize("value", [-1, True, 1.0, "8", 1 << 63])
def test_stdin_limit_rejects_invalid_configurations(value):
    with pytest.raises(ValueError, match="max_stdin_bytes"):
        ExecutionLimits(max_stdin_bytes=value)


@pytest.mark.parametrize("host", HOSTS)
def test_stdin_run_budget_stops_midline_without_reading_past_quota(tmp_path, host):
    source = """drink mut value: String = ""
sip value
pour value
spillage { sip value; pour value } error { pour "caught" }
pour "continued"
"""
    path, artifact, policy = compile_program(tmp_path, source, READ + WRITE + DENY)
    entry = path if host == "run" else artifact
    data = b"\xc3\xa9\r\nxyz\n"
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as feed:
            feed.write(data)
        result = invoke(host, entry, policy, "--max-stdin-bytes", "6", stdin=reader)
        assert_result(result, 1, b"\xc3\xa9\n")
        assert b"stdin byte limit exceeded" in result.stderr
        assert os.read(reader, 128) == b"z\n"
    finally:
        os.close(reader)

    # A new launch gets a fresh quota. Both terminated lines fit exactly.
    result = invoke(host, entry, policy, "--max-stdin-bytes", "8", input=data)
    assert_result(result, 0, b"\xc3\xa9\nxyz\ncontinued\n")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("permitted", [False, True])
def test_zero_stdin_allowance_preserves_stream_and_policy_order(
    tmp_path, host, permitted
):
    source = 'drink mut value: String = ""\nsip value\npour value\n'
    policy_text = (READ if permitted else "") + WRITE + DENY
    path, artifact, policy = compile_program(tmp_path, source, policy_text)
    entry = path if host == "run" else artifact
    stream = tmp_path / "input.bin"
    stream.write_bytes(b"unchanged\n")
    with stream.open("rb") as feed:
        result = invoke(host, entry, policy, "--max-stdin-bytes", "0", stdin=feed)
        assert_result(result, 1 if permitted else 2, b"")
        assert (
            b"stdin byte limit exceeded" if permitted else b"governance denied"
        ) in (result.stderr.lower())
        assert feed.tell() == 0


@pytest.mark.parametrize("host", HOSTS)
def test_failed_utf8_read_charges_bytes_but_eof_consumes_none(tmp_path, host):
    source = """drink mut value: String = "kept"
spillage { sip value } error { pour value }
sip value
pour value
spillage { sip value } error { pour "eof" }
"""
    path, artifact, policy = compile_program(tmp_path, source, READ + WRITE + DENY)
    entry = path if host == "run" else artifact
    data = b"\xff\r\nok\n"
    result = invoke(host, entry, policy, "--max-stdin-bytes", "6", input=data)
    assert_result(result, 1, b"kept\nok\n")
    assert b"stdin byte limit exceeded" in result.stderr
    result = invoke(host, entry, policy, "--max-stdin-bytes", "7", input=data)
    assert_result(result, 0, b"kept\nok\neof\n")


def test_reference_stdin_budget_joins_and_resets_with_execution(monkeypatch):
    lines = iter(["\u00e9", "", "x"])
    monkeypatch.setattr("builtins.input", lambda: next(lines))
    caller = ExecutionDomain(ExecutionLimits(max_stdin_bytes=10))
    definer = ExecutionDomain(ExecutionLimits(max_stdin_bytes=4))
    try:
        with pytest.raises(ExecutionStopped, match="stdin byte limit exceeded"):
            with caller.enter():
                assert stdin_input.read_stdin_line(caller) == "\u00e9"
                with definer.enter():
                    pass
                assert stdin_input.read_stdin_line(caller) == ""
                stdin_input.read_stdin_line(caller)
        # The terminal attempt must not have called the text adapter.
        assert stdin_input.read_stdin_line(caller) == "x"
    finally:
        caller.close()
        definer.close()


@pytest.mark.parametrize("host", HOSTS)
def test_malformed_utf8_is_a_recoverable_line_error(tmp_path, host):
    source = """drink mut value = "kept"
spillage { sip value } error { pour value }
sip value
pour value
"""
    path, artifact, policy = compile_program(tmp_path, source, READ + WRITE + DENY)
    result = invoke(
        host,
        path if host == "run" else artifact,
        policy,
        input=b"\xffbad\n\xef\xbb\xbfnext\n",
    )
    assert_result(result, 0, b"kept\n\xef\xbb\xbfnext\n")


@pytest.mark.parametrize("host", HOSTS)
def test_size_limit_and_oversize_remainder(tmp_path, host):
    source = """drink mut value = "preserved"
spillage { sip value; pour length(value) } error { pour value }
spillage { sip value } error { pour "unavailable" }
pour length(value)
"""
    path, artifact, policy = compile_program(tmp_path, source, READ + WRITE + DENY)
    entry = path if host == "run" else artifact
    result = invoke(host, entry, policy, input=b"x" * STDIN_LINE_LIMIT + b"\n")
    assert_result(
        result, 0, f"{STDIN_LINE_LIMIT}\nunavailable\n{STDIN_LINE_LIMIT}\n".encode()
    )
    result = invoke(
        host, entry, policy, input=b"x" * (STDIN_LINE_LIMIT + 1) + b"\nnext\n"
    )
    assert_result(result, 0, b"preserved\nunavailable\n9\n")


@pytest.mark.parametrize("host", HOSTS)
def test_deadline_stops_a_blocked_read_from_a_redirected_pipe(tmp_path, host):
    source = """drink mut value = ""
pour "waiting"
cleanup { sip value } finally { pour "unexpected finalizer" }
"""
    path, artifact, policy = compile_program(tmp_path, source, READ + WRITE + DENY)
    reader, writer = os.pipe()
    try:
        result = invoke(
            host,
            path if host == "run" else artifact,
            policy,
            "--timeout-seconds",
            "5",
            stdin=reader,
        )
        assert_result(result, 1, b"waiting\n")
        assert b"deadline exceeded" in result.stderr
    finally:
        os.close(reader)
        os.close(writer)


def test_reference_deadline_reaps_reader_after_competing_consumer(monkeypatch):
    reader, writer = os.pipe()
    processes = []
    start_process = subprocess.Popen

    def steal_then_start(*args, **kwargs):
        # Another consumer takes the sole available byte before the worker reads.
        assert os.read(reader, 1) == b"x"
        process = start_process(*args, **kwargs)
        processes.append(process)
        return process

    domain = ExecutionDomain(ExecutionLimits(timeout_seconds=2))
    try:
        with os.fdopen(reader, "r", encoding="utf-8") as stream:
            monkeypatch.setattr(sys, "stdin", stream)
            monkeypatch.setattr(stdin_input.subprocess, "Popen", steal_then_start)
            os.write(writer, b"x")
            with (
                pytest.raises(ExecutionStopped, match="deadline exceeded"),
                domain.enter(),
                stdin_input.governed_stdin(),
            ):
                stdin_input.read_stdin_line(domain)
            assert len(processes) == 1
            assert processes[0].poll() is not None
            os.write(writer, b"next")
            assert os.read(reader, 4) == b"next"
    finally:
        os.close(writer)
        domain.close()


def test_reference_pipe_read_only_consumes_its_step_allowance(monkeypatch):
    reader, writer = os.pipe()
    domain = ExecutionDomain(ExecutionLimits(max_steps=2))
    try:
        with os.fdopen(reader, "r", encoding="utf-8") as stream:
            monkeypatch.setattr(sys, "stdin", stream)
            os.write(writer, b"abc\n")
            with (
                pytest.raises(ExecutionStopped, match="step limit exceeded") as stopped,
                domain.enter(),
                stdin_input.governed_stdin(),
            ):
                stdin_input.read_stdin_line(domain)
            assert stopped.value.steps == 2
            assert os.read(reader, 2) == b"c\n"
    finally:
        os.close(writer)
        domain.close()


def test_reference_cancellation_reaps_blocked_reader(monkeypatch):
    reader, writer = os.pipe()
    processes = []
    started = Event()
    start_process = subprocess.Popen

    def observe_start(*args, **kwargs):
        process = start_process(*args, **kwargs)
        processes.append(process)
        started.set()
        return process

    domain = ExecutionDomain(ExecutionLimits(timeout_seconds=5))

    def cancel():
        assert started.wait(timeout=5)
        assert domain.cancel()

    try:
        with (
            os.fdopen(reader, "r", encoding="utf-8") as stream,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            monkeypatch.setattr(sys, "stdin", stream)
            monkeypatch.setattr(stdin_input.subprocess, "Popen", observe_start)
            cancel_result = pool.submit(cancel)
            with (
                pytest.raises(ExecutionStopped, match="cancelled"),
                domain.enter(),
                stdin_input.governed_stdin(),
            ):
                stdin_input.read_stdin_line(domain)
            cancel_result.result(timeout=5)
            assert len(processes) == 1
            assert processes[0].poll() is not None
    finally:
        os.close(writer)
        domain.close()


def test_node_sip_in_transitive_module_selects_input_transport(tmp_path):
    write(
        tmp_path / "reader.thirsty",
        """glass read_line() -> String {
    drink mut value: String
    sip value
}
""",
    )
    _, artifact, policy = compile_program(
        tmp_path,
        'import "reader.thirsty" as reader\npour reader.read_line()\n',
    )
    result = invoke("run-js", artifact, policy, input=b"from dependency\n")
    assert_result(result, 0, b"from dependency\n")
    manifest = json.loads(
        artifact.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    assert {"action": "read", "target": "stdin"} in manifest["build"][
        "supported_effects"
    ]


def test_node_sip_remains_unavailable_in_pure_or_ungoverned_builds(tmp_path):
    gate = write(tmp_path / "policy.tarl", READ + WRITE + DENY)
    body = "drink mut value: String\nsip value\n"
    pure = write(tmp_path / "pure.thirsty", "module fixture: pure\n" + body)
    regular = write(tmp_path / "ordinary.thirsty", body)
    launch(tmp_path, "build", pure, "--policy", gate, code=1, error="pure")
    launch(
        tmp_path, "build", regular, "--allow-governance-loss", code=1, error="SipStmt"
    )
    assert not pure.with_suffix(".js").exists()
    assert not regular.with_suffix(".js").exists()


def test_node_bootstrap_refuses_tampering_with_same_length(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is required for the verified handoff")
    expected = b"console.log('safe')"
    path = tmp_path / "program.js"
    path.write_bytes(b"console.log('fake')")
    result = subprocess.run(
        [
            node,
            "--input-type=commonjs",
            "--eval",
            _BOOTSTRAP,
            "--",
            str(path),
            str(len(expected)),
            hashlib.sha256(expected).hexdigest(),
        ],
        cwd=tmp_path,
        input=b"console.log('stdin is data')\n",
        capture_output=True,
        timeout=20,
    )
    assert_result(result, 1, b"")
    assert b"Verified Node program handoff failed" in result.stderr


def test_input_permission_does_not_include_stdout(tmp_path):
    source = "drink mut value: String\nsip value\npour value\n"
    path, artifact, policy = compile_program(tmp_path, source, READ + DENY)
    for host, entry in zip(HOSTS, (path, artifact), strict=True):
        result = invoke(host, entry, policy, input=b"unpublished\n")
        assert_result(result, 2, b"")
        assert b"governance denied" in result.stderr.lower()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object startup")
def test_windows_job_failure_keeps_handoff_unpublished(tmp_path, monkeypatch):
    from utf.thirsty_lang import js_process
    from utf.thirsty_lang.execution import ExecutionError

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is required for verified startup")
    code = b"console.log('uncontained')"
    pending = tmp_path / "pending.js"
    final = tmp_path / "program.js"
    pending.write_bytes(code)

    def refuse_job(pid):
        assert pid > 0
        assert pending.read_bytes() == code
        assert not final.exists()
        raise ExecutionError("simulated startup refusal")

    monkeypatch.setattr(js_process, "_assign_windows_job", refuse_job)
    with pytest.raises(ExecutionError, match="simulated startup refusal"):
        js_process.run_with_deadline(
            [
                node,
                "--input-type=commonjs",
                "--eval",
                _BOOTSTRAP,
                "--",
                str(final),
                str(len(code)),
                hashlib.sha256(code).hexdigest(),
            ],
            None,
            os.environ,
            5,
            publication=(pending, final),
        )
    assert pending.read_bytes() == code
    assert not final.exists()

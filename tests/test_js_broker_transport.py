"""Real framed requests through one disposable private Node policy process."""

import io
import json
import os
import shutil
import subprocess
import sys

import pytest

from utf.thirsty_lang.js_broker_transport import BROKER_BOOTSTRAP, REPLY, REQUEST
from utf.thirsty_lang.js_input import READ_FILE_LINE_CHUNK
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, JSON_WIRE_LIMIT

from .test_function_effect_bounds import compile_program, run_both
from .test_js_policy import envelope


def request(**fields):
    payload = json.dumps(fields, ensure_ascii=True).encode("ascii")
    return REQUEST.pack(len(payload)) + payload


def session(root, wire, **overrides):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("THIRSTY_JS_")
    }
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.thirsty_lang.js_policy",
            "--private-session",
        ],
        cwd=root,
        env={**env, **overrides},
        input=wire,
        capture_output=True,
        timeout=45,
        check=False,
    )


def replies(output):
    with io.BytesIO(output) as data:
        responses = []
        while header := data.read(REPLY.size):
            status, size, error_size = REPLY.unpack(header)
            value = data.read(size)
            error = data.read(error_size).decode("utf8")
            assert len(value) == size and len(error.encode("utf8")) == error_size
            responses.append((status, value, error))
        return responses


def test_session_reuses_the_process_and_rechecks_the_live_bound_for_each_request(
    tmp_path,
):
    (tmp_path / "items.txt").write_bytes(b"hello")
    rule = "when true => ALLOW"
    read = dict(
        envelope(rule, READ_FILE_LINE_CHUNK), value="items.txt", offset="0", limit=2
    )
    may_write = dict(
        envelope(rule, "write-file"), value="later.txt", text="must remain absent"
    )
    completed = session(
        tmp_path,
        request(**read)
        + request(**{**read, "value": "missing.txt"})
        + request(**{**read, "offset": "2"})
        + request(**{**read, "effects": []})
        + request(**may_write),
    )
    assert (completed.returncode, completed.stderr) == (0, b"")
    first, missing, second, denied = replies(completed.stdout)
    assert first == (0, b'"6865"', "")
    assert missing[:2] == (GUEST_OPERATION_FAILED, b"")
    assert second == (0, b'"6c6c"', "")
    assert denied[:2] == (2, b"")
    assert (
        "read thirst::file_lines.read:items.txt (effect outside declared bound)"
        in denied[2]
    )
    assert not (tmp_path / "later.txt").exists()


@pytest.mark.parametrize(
    "wire",
    [
        b"\x00",
        REQUEST.pack(0),
        REQUEST.pack(JSON_WIRE_LIMIT + 1),
        REQUEST.pack(2) + b"{",
    ],
    ids=["short-header", "zero-size", "over-limit", "short-payload"],
)
def test_malformed_private_session_is_closed_without_a_response(tmp_path, wire):
    completed = session(tmp_path, wire)
    assert (completed.returncode, completed.stdout, completed.stderr) == (1, b"", b"")


def test_stdout_publication_is_refused_in_private_session(tmp_path):
    completed = session(tmp_path, request(**envelope("when true => ALLOW")))
    assert completed.returncode == 0
    ((status, value, message),) = replies(completed.stdout)
    assert (status, value) == (1, b"")
    assert "Invalid governed Node broker setup" in message
    assert b"caf" not in completed.stdout


def test_expired_session_refuses_file_publication(tmp_path):
    may_write = dict(
        envelope("when true => ALLOW", "write-file"), value="late.txt", text="late"
    )
    completed = session(tmp_path, request(**may_write), THIRSTY_JS_DEADLINE_NS="1")
    assert completed.returncode == 0
    ((status, value, message),) = replies(completed.stdout)
    assert (status, value) == (124, b"")
    assert "deadline exceeded" in message
    assert not (tmp_path / "late.txt").exists()


def stdout_session(root, wire, *, control="pipe", **overrides):
    """Use Node's production descriptor layout, relaying fd 3 to the test."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is required for the stdout broker session")
    bridge = """
const {spawnSync} = require('node:child_process');
const {readFileSync} = require('node:fs');
const child = spawnSync(process.argv[1],
    ['-I', '-B', '-m', 'utf.thirsty_lang.js_policy', '--stdout-session'], {
      input: readFileSync(0),
      stdio: ['pipe', 'inherit', 'inherit', process.argv[2]],
      timeout: 30000,
      windowsHide: true,
    });
if (child.error) throw child.error;
if (child.output[3]) process.stderr.write(child.output[3]);
process.exitCode = child.status ?? 99;
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("THIRSTY_JS_")}
    return subprocess.run(
        [node, "--eval", bridge, "--", sys.executable, control],
        cwd=root,
        env={**env, **overrides},
        input=wire,
        capture_output=True,
        timeout=45,
        check=False,
    )


def test_stdout_session_publishes_directly_and_rechecks_every_decision(tmp_path):
    rule = 'when authority == "worker" => ALLOW\nwhen true => DENY'
    check = envelope(rule, "check-write")
    write = envelope(rule)
    first = dict(write, text="00\x00\ncafé 🚰")
    result = stdout_session(
        tmp_path,
        request(**check)
        + request(**first)
        + request(**check)
        + request(**write)
        + request(**check)
        + request(**dict(write, authority="guest"))
        + request(**write),
    )
    assert result.returncode == 0
    assert result.stdout == (first["text"] + "\n" + write["text"] + "\n").encode()
    *allowed, denied = replies(result.stderr)
    assert allowed == [(0, b"", "")] * 5
    assert denied[:2] == (2, b"")
    assert "denied" in denied[2].lower() and "stdout" in denied[2]


@pytest.mark.parametrize(
    "change",
    [{"effects": []}, {"policy": "when true => DENY"}],
)
def test_stdout_check_is_not_a_grant_for_the_next_request(tmp_path, change):
    rule = "when true => ALLOW"
    write = envelope(rule)
    result = stdout_session(
        tmp_path,
        request(**envelope(rule, "check-write"))
        + request(**{**write, **change})
        + request(**write),
    )
    assert (result.returncode, result.stdout) == (0, b"")
    check, denied = replies(result.stderr)
    assert check == (0, b"", "")
    assert denied[:2] == (2, b"") and "denied" in denied[2].lower()


@pytest.mark.parametrize(
    "bad",
    [
        envelope("when true => ALLOW", "bind"),
        dict(envelope("when true => ALLOW", "json-parse"), value="{}"),
        dict(envelope("when true => ALLOW"), text=7),
        dict(envelope("when true => ALLOW", "check-write"), text="unexpected"),
    ],
)
def test_stdout_session_retires_on_invalid_request(tmp_path, bad):
    wire = request(**bad) + request(**envelope("when true => ALLOW"))
    result = stdout_session(tmp_path, wire)
    assert (result.returncode, result.stdout) == (0, b"")
    ((status, data, message),) = replies(result.stderr)
    assert (status, data) == (1, b"")
    assert "Invalid governed Node broker setup" in message


@pytest.mark.parametrize(
    "wire",
    [
        b"\x00",
        REQUEST.pack(0),
        REQUEST.pack(JSON_WIRE_LIMIT + 1),
        REQUEST.pack(4) + b"{}",
    ],
)
def test_stdout_session_rejects_incomplete_or_invalid_frame(tmp_path, wire):
    result = stdout_session(tmp_path, wire)
    assert (result.returncode, result.stdout, result.stderr) == (1, b"", b"")


def test_stdout_session_requires_control_pipe_before_publication(tmp_path):
    wire = request(**envelope("when true => ALLOW"))
    result = stdout_session(tmp_path, wire, control="ignore")
    assert (result.returncode, result.stdout) == (1, b"")
    assert b"broker failed" in result.stderr


def test_stdout_session_preserves_deadline(tmp_path):
    wire = request(**envelope("when true => ALLOW"))
    result = stdout_session(tmp_path, wire, THIRSTY_JS_DEADLINE_NS="1")
    assert (result.returncode, result.stdout) == (0, b"")
    ((status, data, message),) = replies(result.stderr)
    assert (status, data) == (124, b"")
    assert "deadline exceeded" in message


def test_repeated_stdout_and_nested_publication_on_both_hosts(tmp_path):
    source = """glass answer() -> Int {
    pour "inside"
    return 42
}
pour answer()
drink mut n: Int = 0
refill (n < 64) {
    pour n
    n = n + 1
}
"""
    expected = "inside\n42\n" + "".join(f"{n}\n" for n in range(64))
    rules = (
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'
    )
    run_both(tmp_path, *compile_program(tmp_path, source, rules), output=expected)


def test_verified_stdout_and_private_json_remain_separate(tmp_path):
    source = """import "thirst::json" as json
pour "before"
pour json.stringify(json.parse("[1,2]"))
pour "after"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="before\n[1, 2]\nafter\n",
    )


def test_stdout_worker_never_restarts_after_lost_channel(tmp_path):
    """An exited broker cannot be replaced under the same verified launch."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is required for broker lifecycle checks")
    script = BROKER_BOOTSTRAP + """
const {spawnSync} = privateBroker.childProcesses;
function dispatch(input) {
    return spawnSync(process.env.THIRSTY_JS_PYTHON, ['-I', '-B', '-m', 'utf.thirsty_lang.js_policy'], {
        input: Buffer.from(JSON.stringify(input), 'utf8'),
        stdio: ['pipe', 'inherit', 'pipe'],
        maxBuffer: Number(process.argv[1]),
        windowsHide: true,
    });
}
const [first, denied, late] = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
try {
    if (dispatch(first).status !== 0) throw new Error('first write failed');
    if (dispatch(denied).status !== 2) throw new Error('missing denial');
    if (!dispatch(late).error) throw new Error('session resumed');
} finally {
    privateBroker.close();
}
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("THIRSTY_JS_")}
    messages = [
        dict(envelope("when true => ALLOW"), text="once"),
        dict(envelope("when true => DENY"), text="denied"),
        dict(envelope("when true => ALLOW"), text="late"),
    ]
    result = subprocess.run(
        [node, "--eval", script, "--", str(JSON_WIRE_LIMIT)],
        cwd=tmp_path,
        env={**env, "THIRSTY_JS_PYTHON": sys.executable},
        input=json.dumps(messages).encode(),
        capture_output=True,
        timeout=45,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, b"once\n", b"")

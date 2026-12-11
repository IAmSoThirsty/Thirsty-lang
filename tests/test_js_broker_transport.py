"""Real framed requests through one disposable private Node policy process."""

import io
import json
import os
import subprocess
import sys

import pytest

from utf.thirsty_lang.js_broker_transport import REPLY, REQUEST
from utf.thirsty_lang.js_input import READ_FILE_LINE_CHUNK
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, JSON_WIRE_LIMIT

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

"""The governed Node stdout adapter uses the reference broker and proof route."""

import io
import json
import os
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang import js_policy
from utf.thirsty_lang.js_policy import _serve, validate_js_policy
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED
from utf.thirsty_lang.module_system import ModuleCache, _make_json_module


def exchange(request, *, private_json=False):
    data = (
        request if isinstance(request, bytes) else json.dumps(request).encode("utf-8")
    )
    stdout = io.BytesIO()
    stderr = io.StringIO()
    status = _serve(io.BytesIO(data), stdout, stderr, private_json=private_json)
    return status, stdout.getvalue(), stderr.getvalue()


def envelope(policy, operation="write", subject="worker"):
    request = {"op": operation, "policy": policy, "authority": subject}
    if operation == "write":
        request["text"] = "café\n🚰"
    return request


def test_json_stringification_rejects_a_non_string_codec_result(monkeypatch):
    codec = _make_json_module()
    codec["stringify"] = lambda _value: 17
    monkeypatch.setitem(ModuleCache, "thirst::json", codec)
    request = dict(envelope("when true => ALLOW", "json-stringify"), value="hello")

    code, output, message = exchange(request, private_json=True)

    assert code == 1
    assert output == b""
    assert "Invalid governed Node JSON operation" in message


def test_broker_does_not_return_success_if_cleanup_suppresses_a_failure(monkeypatch):
    def fail_schema(_runtime):
        raise RuntimeError("schema store unavailable")

    monkeypatch.setenv("THIRSTY_JS_AUDIT_DB", "fixture.sqlite")
    monkeypatch.delenv("THIRSTY_JS_REQUIRE_AUDIT", raising=False)
    monkeypatch.setattr(
        js_policy, "TarlAuditArchive", lambda *_, **__: suppress(RuntimeError)
    )
    monkeypatch.setattr(TarlRuntime, "ensure_context_schema", fail_schema)

    code, output, message = exchange(envelope("when true => ALLOW"))

    assert code == 1
    assert output == b""
    assert "Governed Node broker exited without a result" in message


@pytest.mark.parametrize(
    "policy,subject",
    [
        (
            'policy stdout:\nwhen action == "write" and target == "stdout" => ALLOW',
            "worker",
        ),
        ('when authority == "named" => ALLOW\nwhen true => DENY', "named"),
        ('when authority_subject == "named" => ALLOW\nwhen true => DENY', "other"),
        (
            'when not authority_authenticated and "write" not in authority_grants => ALLOW',
            "user",
        ),
        ("when authority_authenticated => ALLOW", "signed-looking"),
        ('when target == "stdout" => DENY\nwhen action == "write" => ALLOW', "user"),
        ('when target == "stdout" => ESCALATE\nwhen true => ALLOW', "user"),
        ('when action in ["read", "write"] => ALLOW', "user"),
        ('when STARTS_WITH(authority, "trusted/") => ALLOW', "trusted/editor"),
        ('when action == "read" => ALLOW', "user"),
        ('when authority == "a#//b" => ALLOW  # comment', "a#//b"),
    ],
)
def test_check_and_output_follow_reference_broker(policy, subject):
    validate_js_policy(policy)
    runtime = TarlRuntime(PolicyParser.parse(policy))
    try:
        decision = CapabilityBroker(runtime, authority=subject).request(
            "write", "stdout"
        )
        assert decision.proof.verdict == decision.verdict.value
    finally:
        runtime.shutdown()

    assert exchange(envelope(policy, "bind", subject)) == (0, b"", "")
    for operation in ("check-write", "write"):
        status, output, error = exchange(envelope(policy, operation, subject))
        if decision.allowed:
            assert status == 0 and error == ""
            assert output == ("café\n🚰\n".encode() if operation == "write" else b"")
        else:
            assert status == 2 and output == b""
            assert decision.verdict.value in error


@pytest.mark.parametrize(
    "policy",
    [
        "",
        "# only comments",
        "policy empty",
        "policy a:\npolicy a:\nwhen true => ALLOW",
        "policy a:\nwhen true => ALLOW\npolicy b:\nwhen false => DENY",
        "policy a EXTENDS b:\nwhen true => ALLOW",
        "policy a: ignored\nwhen true => ALLOW",
        'INCLUDE "other.tarl"\nwhen true => ALLOW',
        "valid_until: 2030-01-01\nwhen true => ALLOW",
        "when true => ALLOW for: 3h",
        "policy_set a:\ncombine UNION [other]\ndefault: ALLOW",
        "otherwise DENY\nwhen true => ALLOW",
        "when true => DENY\nwhen (true) => ALLOW",
        "when action == missing => ALLOW",
        'when role == "admin" => ALLOW',
        'when target.title == "stdout" => ALLOW',
        'when "grant" in source:grants => ALLOW',
        'when action == "unfinished => ALLOW',
        'when action in ["read" "write"] => ALLOW',
        'when action in ["write",] => ALLOW',
        'when CONTAINS(target "out") => ALLOW',
        "when CONTAINS(target,) => ALLOW",
        "when CONTAINS(target) => ALLOW",
        "when unknown(action) => ALLOW",
        "when action == 7 => ALLOW",
        "when action == target => ALLOW",
    ],
)
def test_build_and_helper_reject_unsupported_or_ambiguous_policy(policy):
    with pytest.raises(ValueError):
        validate_js_policy(policy)
    assert exchange(envelope(policy))[0:2] == (1, b"")


@pytest.mark.parametrize("operation", ["bind", "check-write", "write"])
@pytest.mark.parametrize("subject", [None, "", " \t\n", False, {"subject": "user"}])
def test_host_requires_a_nonblank_string_subject(operation, subject):
    assert exchange(envelope("when true => ALLOW", operation, subject))[0:2] == (1, b"")


@pytest.mark.parametrize(
    "raw_request",
    [
        b"[]",
        b"\xff",
        b'{"op":"bind","op":"write"}',
        b"{} {}",
        {"op": "write", "authority": "worker", "policy": "when true => ALLOW"},
        dict(envelope("when true => ALLOW"), text=3),
        dict(envelope("when true => ALLOW"), text="\ud800"),
        dict(envelope("when true => ALLOW"), authority="\ud800"),
        envelope('when authority == "\ud800" => ALLOW'),
        dict(envelope("when true => ALLOW"), target="/tmp/output"),
        dict(envelope("when true => ALLOW"), action="read"),
        dict(envelope("when true => ALLOW"), authority_authenticated=True),
        dict(envelope("when true => ALLOW"), context_schema={}),
        dict(envelope("when true => ALLOW", "bind"), text="unused"),
    ],
)
def test_invalid_envelopes_have_no_output(raw_request):
    status, output, error = exchange(raw_request)
    assert status == 1 and output == b""
    assert error and "Traceback" not in error


def test_unavailable_schema_or_broker_stops_publication(monkeypatch):
    def unavailable(self, action, target):
        raise RuntimeError("internal diagnostic")

    monkeypatch.setattr(CapabilityBroker, "require", unavailable)
    status, data, error = exchange(envelope("when true => ALLOW"))
    assert status == 2 and not data and "internal diagnostic" not in error

    monkeypatch.setattr(TarlRuntime, "ensure_context_schema", lambda self: False)
    assert exchange(envelope("when true => ALLOW", "bind"))[:2] == (1, b"")


def test_check_then_write_requests_two_fresh_canonical_proofs(monkeypatch):
    calls = []
    real = CapabilityBroker.require

    def checked(self, action, target):
        decision = real(self, action, target)
        calls.append((action, target, decision.proof))
        return decision

    monkeypatch.setattr(CapabilityBroker, "require", checked)
    for operation in ("bind", "check-write", "write"):
        assert exchange(envelope("when true => ALLOW", operation))[0] == 0
    assert [(action, target) for action, target, _ in calls] == [
        ("write", "stdout")
    ] * 2
    assert calls[0][2] is not calls[1][2]


def test_import_and_private_json_require_the_exact_target(monkeypatch):
    policy = 'when action == "import" and target == "thirst::json" => ALLOW'
    request = envelope(policy, "import")
    assert exchange(dict(request, module="thirst::json")) == (0, b"", "")
    assert exchange(dict(request, module="thirst::collections"))[:2] == (2, b"")
    assert exchange(dict(request, module="thirst::fs"))[:2] == (2, b"")
    assert exchange(dict(request, module="thirst::process"))[:2] == (1, b"")

    text = '{"9":9007199254740993,"1":-0.0}'
    status, reply, errors = exchange(
        dict(envelope(policy, "json-parse"), value=text), private_json=True
    )
    assert (status, errors) == (0, "")
    assert json.loads(reply) == [
        "dict",
        [["9", ["int", "9007199254740993"]], ["1", ["float", "-0.0"]]],
    ]
    status, rendered, errors = exchange(
        dict(envelope(policy, "json-stringify"), value=json.loads(reply)),
        private_json=True,
    )
    assert (status, errors, json.loads(rendered)) == (
        0,
        "",
        '{"9": 9007199254740993, "1": -0.0}',
    )

    def forbidden(*args):
        pytest.fail("JSON codec entered without import permission")

    monkeypatch.setattr("utf.thirsty_lang.js_policy.json_response", forbidden)
    system = 'when action == "import" and target == "thirst::collections" => ALLOW'
    assert exchange(
        dict(envelope(system, "json-parse"), value=text), private_json=True
    )[:2] == (2, b"")


def test_private_mode_bounds_reads_and_has_no_publish_operation(monkeypatch):
    assert exchange(envelope("when true => ALLOW"), private_json=True)[:2] == (1, b"")
    assert exchange(dict(envelope("when true => ALLOW", "json-parse"), value="null"))[
        :2
    ] == (1, b"")
    monkeypatch.setattr("utf.thirsty_lang.js_policy.JSON_WIRE_LIMIT", 32)

    def must_not_decode(*args):
        pytest.fail("oversized request reached the decoder")

    monkeypatch.setattr("utf.thirsty_lang.js_policy.load_context_json", must_not_decode)
    stdin, stdout, stderr = io.BytesIO(b"x" * 64), io.BytesIO(), io.StringIO()
    assert _serve(stdin, stdout, stderr, private_json=True) == 1
    assert stdin.tell() == 33
    assert stdout.getvalue() == b""


@pytest.mark.parametrize(
    ("operation", "value"),
    [
        ("json-parse", '{"same": 1, "same": 2}'),
        ("json-parse", "[1e999]"),
        pytest.param("json-parse", " " * (1_048_576 + 1), id="oversize-text"),
        ("json-stringify", ["dict", [["x", None], ["x", True]]]),
        ("json-stringify", ["int", "1.5"]),
        pytest.param("json-stringify", ["int", "1" * 4_301], id="oversize-integer"),
        ("json-stringify", ["float", "NaN"]),
        ("json-stringify", ["unknown", []]),
    ],
)
def test_invalid_json_has_no_private_reply(operation, value):
    status, data, diagnostic = exchange(
        dict(envelope("when true => ALLOW", operation), value=value), private_json=True
    )
    assert data == b""
    if operation == "json-parse":
        assert status == GUEST_OPERATION_FAILED
        assert "JSON operation failed" in diagnostic
    else:
        assert status == 1
        assert "Invalid governed Node JSON operation" in diagnostic


def test_admitted_file_error_is_recoverable_but_its_details_stay_private(monkeypatch):
    def unavailable(parts, limit):
        raise FileNotFoundError("must not disclose the host path")

    monkeypatch.setattr("utf.thirsty_lang.js_policy.read_file", unavailable)
    request = dict(
        envelope("when true => ALLOW", "read-file"), value="absent.txt", limit=64
    )
    assert exchange(request, private_json=True) == (
        GUEST_OPERATION_FAILED,
        b"",
        "Governed Node input read failed\n",
    )


def test_module_protocol_has_utf8_stdout_and_a_process_exit_status(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    for policy, expected_status in (
        ("when true => ALLOW", 0),
        ("when true => ESCALATE", 2),
    ):
        result = subprocess.run(
            [sys.executable, "-m", "utf.thirsty_lang.js_policy"],
            cwd=tmp_path,
            env=env,
            input=json.dumps(envelope(policy)).encode(),
            capture_output=True,
            check=False,
            timeout=60,
        )
        assert result.returncode == expected_status
        assert result.stdout == ("café\n🚰\n".encode() if expected_status == 0 else b"")
        assert b"Traceback" not in result.stderr


def test_read_requires_separate_import_and_exact_read_grants(monkeypatch):
    monkeypatch.setenv("THIRSTY_FIXTURE", "synthetic input")
    import_rule = 'when action == "import" and target == "thirst::env" => ALLOW\n'
    read_rule = 'when action == "read" and target == "thirst::env.get:THIRSTY_FIXTURE" => ALLOW\n'
    for policy in (import_rule, read_rule, import_rule + read_rule):
        request = dict(
            envelope(policy, "read-env"), value="THIRSTY_FIXTURE", fallback=""
        )
        result = exchange(request, private_json=True)
        if policy == import_rule + read_rule:
            assert result == (0, b'"synthetic input"', "")
        else:
            assert result[:2] == (2, b"")
    assert exchange(request)[:2] == (1, b"")
    assert exchange(dict(request, value="THIRSTY_JS_AUTHORITY"), private_json=True)[
        :2
    ] == (1, b"")

    def must_not_open(*args):
        pytest.fail("denied or invalid file request reached native open")

    monkeypatch.setattr("utf.thirsty_lang.js_policy.read_file", must_not_open)
    request = dict(
        envelope(
            'when action == "import" and target == "thirst::fs" => ALLOW', "read-file"
        ),
        value="synthetic.txt",
        limit=100,
    )
    assert exchange(request, private_json=True)[:2] == (2, b"")
    assert exchange(dict(request, value="../fixture.txt"), private_json=True)[:2] == (
        1,
        b"",
    )

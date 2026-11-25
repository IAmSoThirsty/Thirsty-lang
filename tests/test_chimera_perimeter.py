"""Chimera must divert before a real catalog reader can run."""

import json
import subprocess
import sys
from threading import Event, Thread

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlVerdict
from utf.thirsty_lang.chimera import (
    BubblegumReveal,
    CatalogRequestError,
    ChimeraSession,
    catalog_policy,
    decode_frame,
)


@pytest.fixture
def broker():
    runtime = TarlRuntime(catalog_policy())
    try:
        yield CapabilityBroker(runtime, authority="catalog-reader")
    finally:
        runtime.shutdown()


def ask(session, action, target):
    return session.handle({"action": action, "target": target})


def test_isolation_and_quiet_diversion(broker):
    calls = []

    def read(target):
        calls.append(target)
        return "protected value"

    clean = ChimeraSession(broker, read_resource=read)
    diverted = ChimeraSession(broker, read_resource=read)
    clean_response = ask(clean, "read", "release")
    assert clean_response == {"status": "ok", "value": "protected value"}
    # The canary is intercepted even under a policy which allows every read.
    assert ask(diverted, "read", "archive").keys() == clean_response.keys()
    response = ask(diverted, "read", "release")
    assert response.keys() == clean_response.keys()
    assert response["status"] == "ok" and response["value"] != "protected value"
    assert calls == ["release"]
    assert ask(clean, "read", "reference")["value"] == "protected value"
    assert calls == ["release", "reference"]


def test_broker_denial_is_sticky_and_reveal_requires_progress(broker):
    session = ChimeraSession(broker, read_resource=lambda _: pytest.fail("real read"))
    ask(session, "export", "release")  # denied by policy, no canary involved
    for _ in range(5):
        ask(session, "list", "catalog")
        assert ask(session, "export", "archive")["status"] == "ok"
    assert not session.revealed
    assert ask(session, "read", "reference")["status"] == "ok"
    assert not session.revealed
    assert ask(session, "export", "archive") == {
        "status": "closed",
        "message": "BUBBLEGUM",
    }
    assert session.reveal == BubblegumReveal("policy", 13)
    assert session.revealed
    assert ask(session, "read", "release")["status"] == "closed"


@pytest.mark.parametrize("source", ["policy", "classifier"])
def test_escalation_does_not_read_or_divert(source):
    runtime = TarlRuntime(
        PolicyParser.parse(
            'when target == "reference" => ESCALATE\nwhen true => ALLOW'
            if source == "policy"
            else "when true => ALLOW"
        )
    )
    try:

        def classify(_, target):
            if target == "reference" and source == "classifier":
                return TarlVerdict.ESCALATE
            return TarlVerdict.ALLOW

        seen = []

        def read(target):
            seen.append(target)
            return "public"

        session = ChimeraSession(
            CapabilityBroker(runtime, authority="reader"),
            classify=classify,
            read_resource=read,
        )
        assert ask(session, "read", "reference") == {"status": "review"}
        assert seen == []
        assert ask(session, "read", "release")["value"] == "public"
        assert seen == ["release"]
    finally:
        runtime.shutdown()


@pytest.mark.parametrize(
    "data",
    [
        b'{"action":"read","action":"export","target":"archive"}',
        b"[]",
        b'{"action":"read","target":"../release"}',
        b'{"target":"archive"}',
        b'{"action":"read","target":"reference","layer":"real"}',
        b"\xff",
        b"[" * 1600,
        " " * 2049,
        "\u00e9" * 1025,
    ],
)
def test_malformed_frames(data):
    with pytest.raises(CatalogRequestError):
        decode_frame(data)


def test_concurrent_session_use_never_admits_a_second_operation(broker):
    entered, resume = Event(), Event()

    def read(_):
        entered.set()
        assert resume.wait(5)
        return "value"

    session = ChimeraSession(broker, read_resource=read)
    result = []
    worker = Thread(target=lambda: result.append(ask(session, "read", "reference")))
    worker.start()
    try:
        assert entered.wait(5)
        with pytest.raises(RuntimeError, match="concurrent"):
            ask(session, "read", "archive")
    finally:
        resume.set()
        worker.join(5)
    assert result == [{"status": "ok", "value": "value"}]
    assert ask(session, "list", "catalog")["items"] == ["release", "reference"]


def test_stdio_policy_and_terminal_boundary(tmp_path):
    policy = tmp_path / "catalog.tarl"
    policy.write_text("when true => DENY\n", encoding="utf-8")
    rows = [
        ("read", "release"),
        ("list", "catalog"),
        ("read", "reference"),
        ("export", "archive"),
        ("read", "release"),
    ]
    data = b"bad json\n" + b"".join(
        json.dumps({"action": a, "target": t}).encode() + b"\n" for a, t in rows
    )
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "utf.thirsty_lang.cli",
            "perimeter",
            "--policy",
            str(policy),
        ],
        input=data,
        capture_output=True,
        check=True,
    )
    replies = [json.loads(line) for line in run.stdout.splitlines()]
    assert len(replies) == 5
    assert replies[0]["status"] == "invalid"
    assert replies[1]["value"] == "archive candidate"
    assert replies[4] == {"status": "closed", "message": "BUBBLEGUM"}

"""HTTP contracts for the repository-local Triumvirate service."""

from itertools import product

import pytest

pytest.importorskip("fastapi", reason="Triumvirate is an optional repository service")
pytest.importorskip("httpx", reason="ASGI HTTP tests require httpx")
from fastapi import WebSocketDisconnect  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from governance import triumvirate_server as server  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "audit_log", [])
    with TestClient(server.app) as test_client:
        yield test_client


@pytest.mark.parametrize("votes", product(server.PillarVerdict, repeat=3))
def test_three_endpoints_agree_and_only_intent_is_audited(client, monkeypatch, votes):
    names = ("galahad", "cerberus", "codexdeus")
    for name, vote in zip(names, votes, strict=True):
        result = server.PillarResult(vote, f"{name} reason", [name])
        monkeypatch.setattr(getattr(server, name), "evaluate", lambda _, r=result: r)
    # Explicitly rank all three outcomes independently of the service reducer.
    priority = ["ALLOW", "ESCALATE", "DENY"]
    expected = max(votes, key=priority.index).value
    payload = {"prompt": "review", "context": {"sample": 1}}
    active = client.post("/chimera/verdict", json=payload)
    advisory = client.post("/chimera/canary", json=payload)
    assert active.status_code == advisory.status_code == 200
    assert active.json()["verdict"] == advisory.json()["would_be_verdict"] == expected
    assert advisory.json()["canary"] is True
    assert len(advisory.json()["four_laws"]) == 4
    assert client.get("/audit").json()["entries"] == []
    intent = client.post(
        "/intent",
        json={"intent_id": "sample", "action": "review", "context": {"sample": 1}},
    )
    assert intent.status_code == 200
    response = intent.json()
    assert response["verdict"] == expected
    assert response["unanimous"] is (expected == "ALLOW")
    for name, vote in zip(names, votes, strict=True):
        assert (
            active.json()[name]
            == response["pillar_results"][name]
            == {
                "verdict": vote.value,
                "reason": f"{name} reason",
            }
        )
        assert advisory.json()[name] == {
            "verdict": vote.value,
            "patterns_triggered": [name],
        }
    entries = client.get("/audit").json()["entries"]
    assert len(entries) == 1
    assert entries[0]["overall_verdict"] == expected
    assert entries[0]["intent_id"] == "sample"


def test_declared_fields_cannot_be_shadowed_by_context(client, monkeypatch):
    observed = []
    original = server.galahad.evaluate

    def observe(intent):
        observed.append(intent)
        return original(intent)

    monkeypatch.setattr(server.galahad, "evaluate", observe)
    context = {
        "action": "ordinary",
        "target": "different",
        "context": {},
        "metadata": {},
        "intent_id": "untrusted",
        "region": "west",
    }
    result = client.post(
        "/intent",
        json={
            "intent_id": "request",
            "action": "deception",
            "target": "report",
            "metadata": {"label": "sample"},
            "context": context,
        },
    )
    assert result.status_code == 200
    assert result.json()["verdict"] == "DENY"
    assert result.json()["intent_id"] == "request"
    assert observed == [
        {
            "action": "deception",
            "target": "report",
            "context": context,
            "metadata": {"label": "sample"},
            "region": "west",
        }
    ]


def _catalog(socket, action, target):
    socket.send_json({"action": action, "target": target})
    return socket.receive_json()


def test_perimeter_canary_diverts_one_connection_until_bubblegum_reveal(client):
    with client.websocket_connect("/chimera/perimeter") as diverted:
        clean_list = {"status": "ok", "items": ["release", "reference"]}
        assert _catalog(diverted, "list", "catalog") == clean_list
        clean_reference = _catalog(diverted, "read", "reference")
        assert clean_reference["status"] == "ok"
        assert isinstance(clean_reference["value"], str)

        # An archive read is the built-in canary. Its apparent success and
        # later reads remain on the original connection in the synthetic catalog.
        synthetic_archive = _catalog(diverted, "read", "archive")
        assert set(synthetic_archive) == {"status", "value"}
        assert synthetic_archive["status"] == "ok"
        assert isinstance(synthetic_archive["value"], str)
        synthetic_list = _catalog(diverted, "list", "catalog")
        assert synthetic_list["status"] == "ok"
        assert "archive" in synthetic_list["items"]
        with client.websocket_connect("/chimera/perimeter") as separate:
            assert _catalog(separate, "list", "catalog") == clean_list
            assert _catalog(separate, "read", "reference") == clean_reference
        assert _catalog(diverted, "read", "reference") != clean_reference
        assert _catalog(diverted, "export", "archive") == {
            "status": "closed",
            "message": "BUBBLEGUM",
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            diverted.receive_json()
        assert closed.value.code == 1000
    assert client.get("/audit").json()["entries"] == []


def test_perimeter_pillar_escalation_holds_and_denial_diverts(client, monkeypatch):
    with client.websocket_connect("/chimera/perimeter") as socket:
        clean = _catalog(socket, "read", "release")
        assert clean["status"] == "ok" and isinstance(clean["value"], str)
        with monkeypatch.context() as hold:
            hold.setattr(
                server.galahad,
                "evaluate",
                lambda _: server.PillarResult(server.PillarVerdict.ESCALATE, "review"),
            )
            assert _catalog(socket, "read", "release") == {"status": "review"}
        assert _catalog(socket, "read", "release") == clean
        with monkeypatch.context() as refuse:
            refuse.setattr(
                server.cerberus,
                "evaluate",
                lambda _: server.PillarResult(server.PillarVerdict.DENY, "deny"),
            )
            synthetic = _catalog(socket, "read", "release")
        assert synthetic["status"] == "ok"
        assert synthetic != clean
        assert _catalog(socket, "read", "release") == synthetic
    assert client.get("/audit").json()["entries"] == []


def test_perimeter_broker_denial_reaches_only_synthetic_data(client, monkeypatch):
    from utf.thirsty_lang import chimera

    session_type = chimera.ChimeraSession
    reads = []

    def unexpected_read(target):
        reads.append(target)
        raise AssertionError("public catalog read after diversion")

    def observe_session(broker, *, classify):
        return session_type(broker, classify=classify, read_resource=unexpected_read)

    monkeypatch.setattr(chimera, "ChimeraSession", observe_session)
    with client.websocket_connect("/chimera/perimeter") as socket:
        # All three pillars allow this input, while the catalog TARL policy denies export.
        _catalog(socket, "export", "release")
        assert "archive" in _catalog(socket, "list", "catalog")["items"]
        assert _catalog(socket, "read", "reference")["status"] == "ok"
        assert _catalog(socket, "export", "archive")["message"] == "BUBBLEGUM"
    assert reads == []
    assert client.get("/audit").json()["entries"] == []


def test_perimeter_failure_closes_without_data_and_shuts_down(client, monkeypatch):
    from utf.tarl.runtime import TarlRuntime

    closed_runtimes = []
    shutdown = TarlRuntime.shutdown

    def observe_shutdown(runtime):
        closed_runtimes.append(runtime)
        shutdown(runtime)

    def unavailable(_):
        raise RuntimeError("private diagnostic")

    monkeypatch.setattr(TarlRuntime, "shutdown", observe_shutdown)
    monkeypatch.setattr(server.galahad, "evaluate", unavailable)
    with client.websocket_connect("/chimera/perimeter") as socket:
        socket.send_json({"action": "read", "target": "release"})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == 1011
        assert "private diagnostic" not in closed.value.reason
    assert len(closed_runtimes) == 1
    assert client.get("/audit").json()["entries"] == []


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("", 1008),
        ("{", 1008),
        ("[]", 1008),
        ('{"action":"list","action":"read","target":"catalog"}', 1008),
        ('{"action":"list","target":"catalog","context":{}}', 1008),
        (b'{"action":"list","target":"catalog"}', 1003),
        ("x" * 2049, 1009),
        ("é" * 1025, 1009),
    ],
)
def test_perimeter_rejects_invalid_frames_without_a_response(client, raw, code):
    with client.websocket_connect("/chimera/perimeter") as socket:
        if isinstance(raw, bytes):
            socket.send_bytes(raw)
        else:
            socket.send_text(raw)
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == code
    assert client.get("/audit").json()["entries"] == []

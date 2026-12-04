"""Verify binary policy admission, proof binding, and projection limits."""

import json
from copy import deepcopy
from hashlib import sha256

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.context import prepare_context
from utf.thirsty_lang.governed_values import (
    MAX_BINARY_BYTES,
    NATIVE_MARKER,
    NATIVE_PROFILE,
    GovernedValueError,
    governed_call_context,
    project_governed_context,
)
from utf.thirsty_lang.js_governed import decode_governed_snapshot

from .test_function_effect_bounds import compile_program, run_both
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch

PAYLOAD = b"\x00\xff\r\nlocal synthetic packet!"
AUTHORITY = {
    "authority": "reviewer",
    "authority_subject": "reviewer",
    "authority_authenticated": False,
    "authority_grants": [],
}
ALLOW = "when true => ALLOW\n"


def binary_node(size, digest):
    return {
        NATIVE_MARKER: {
            "profile": NATIVE_PROFILE,
            "kind": "bytes",
            "name": "Bytes",
        },
        "byte_length": size,
        "sha256": digest,
    }


def expected_node(data):
    return binary_node(len(data), sha256(data).hexdigest())


def test_exact_octets_have_a_stable_envelope_and_no_payload():
    for data in (b"", PAYLOAD):
        source = {"device": {"packet": data}}
        expected = {"device": {"packet": expected_node(data)}}
        assert project_governed_context(source) == expected
        assert decode_governed_snapshot(json.dumps(expected)) == expected
    assert expected_node(PAYLOAD) != expected_node(PAYLOAD[::-1])

    class DerivedBytes(bytes):
        pass

    with pytest.raises(GovernedValueError, match="unsupported"):
        project_governed_context({"packet": DerivedBytes(PAYLOAD)})


def test_raw_byte_budget_counts_all_aliased_expansions():
    image = b"\xff" * (MAX_BINARY_BYTES // 2)
    whole = {"first": image, "also": [image]}
    projected = project_governed_context(whole)
    assert decode_governed_snapshot(json.dumps(projected)) == projected
    with pytest.raises(GovernedValueError, match="binary byte budget"):
        project_governed_context({**whole, "extra": b"x"})
    too_large = {**projected, "extra": expected_node(b"x")}
    with pytest.raises(ValueError, match="binary byte budget"):
        decode_governed_snapshot(json.dumps(too_large))


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("byte_length", True),
        ("byte_length", -1),
        ("byte_length", 0),
        ("byte_length", MAX_BINARY_BYTES + 1),
        ("sha256", "A" * 64),
        ("sha256", "0" * 63),
        ("payload", [0, 255]),
        (NATIVE_MARKER, {"profile": NATIVE_PROFILE, "name": "Bytes", "kind": "other"}),
    ],
)
def test_malformed_binary_metadata_is_denied_by_the_private_broker(key, bad):
    value = expected_node(PAYLOAD)
    value[key] = bad
    request = {
        **envelope(ALLOW, "governed-call"),
        "call_fields": ["packet"],
        "name": "inspect_packet",
        "value": json.dumps({"packet": value}),
    }
    status, data, error = exchange(request, private_json=True)
    assert status == 2 and data == b"" and "invalid governed context" in error


def test_dotted_alias_cannot_enlarge_the_normalized_binary_envelope():
    expected = expected_node(PAYLOAD)
    digest = expected["sha256"]
    valid_guest = {"payload": {"packet": PAYLOAD, "packet.sha256": digest}}
    valid_wire = {"payload": {"packet": expected, "packet.sha256": digest}}
    assert project_governed_context(valid_guest) == valid_wire
    assert decode_governed_snapshot(json.dumps(valid_wire)) == valid_wire

    invalid_guest = {"payload": {"packet": PAYLOAD, "packet.extra": "false authority"}}
    with pytest.raises(GovernedValueError, match="unexpected field"):
        project_governed_context(invalid_guest)
    invalid_wire = deepcopy(valid_wire)
    invalid_wire["payload"]["packet.extra"] = "false authority"
    with pytest.raises(ValueError, match="unexpected field"):
        decode_governed_snapshot(json.dumps(invalid_wire))


def test_policy_admits_the_exact_binary_identity_and_archives_the_context_hash(
    tmp_path,
):
    root = tmp_path / "guest"
    qualifier = (
        'action == "inspect_packet" '
        'and VALUE_OR(packet.__thirsty_native__.kind, "") == "bytes" '
        f"and VALUE_OR(packet.byte_length, 0) == {len(PAYLOAD)} "
        f'and VALUE_OR(packet.sha256, "") == "{sha256(PAYLOAD).hexdigest()}"'
    )
    policy_text = (
        'when action == "import" and VALUE_OR(target, "") == "thirst::fs" => ALLOW\n'
        'when action == "read" and VALUE_OR(target, "") == "thirst::fs.read_bytes:packet.bin" => ALLOW\n'
        f"when {qualifier} => ALLOW\n"
        'when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    source, artifact, policy = compile_program(
        root,
        """import "thirst::fs" as fs
glass inspect_packet(packet: Bytes) -> Bytes effects [write "stdout"]
    requires packet[0] == 0 ensures result == packet {
    pour "admitted"
    return packet[:]
}
drink passed: Bytes = inspect_packet(fs.read_bytes("packet.bin"))
pour passed[1]
""",
        policy_text,
    )
    data = root / "packet.bin"
    data.write_bytes(PAYLOAD)
    expected_hash = prepare_context(
        governed_call_context(
            "inspect_packet", {"packet": expected_node(PAYLOAD)}, AUTHORITY
        )
    ).original_context_hash
    for host, entry in (("run", source), ("run-js", artifact)):
        archive_path = tmp_path / f"binary-{host}.sqlite3"
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reviewer",
            "--audit-db",
            archive_path,
            "--require-audit",
            output="admitted\n255\n",
        )
        with TarlAuditArchive(str(archive_path), create=False) as archive:
            assert archive.verify_chain().valid
            matching = [
                proof
                for proof in archive.query(verdict="ALLOW")
                if proof.matched_condition == qualifier
            ]
        assert len(matching) == 1
        proof = matching[0]
        assert proof.original_context_hash == expected_hash
        assert proof.launch_binding and proof.launch_binding.host == (
            "node" if host == "run-js" else "reference"
        )
        assert PAYLOAD not in archive_path.read_bytes()

    data.write_bytes(PAYLOAD[:-1] + b"?")
    run_both(
        root, source, artifact, policy, code=2, output="", error="governance denied"
    )


@pytest.mark.parametrize(
    ("clause", "visible"),
    [("requires replace(packet)", ""), ("ensures replace(result)", "body\n")],
)
def test_binary_digest_detects_equal_length_substitution_in_live_snapshots(
    tmp_path, clause, visible
):
    source, artifact, policy = compile_program(
        tmp_path,
        f"""import "thirst::collections" as seq
glass replace(packet: Reservoir[Bytes]) -> Bool {{
    packet[0] = seq.bytes([0, 254])
    return true
}}
glass inspect_packet(packet: Reservoir[Bytes]) -> Reservoir[Bytes] {clause} {{
    pour "body"
    return packet
}}
inspect_packet([seq.bytes([0, 255])])
""",
        ALLOW,
    )
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=2,
        output=visible,
        error="context changed",
    )


def test_binary_envelope_merge_denies_before_the_entry_predicate(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """import "thirst::collections" as seq
glass reactive() -> Bool { pour "predicate"; return true }
glass inspect_packet(payload) requires reactive() { pour "body" }
inspect_packet({"packet": seq.bytes([0, 255]), "packet.extra": "injected"})
""",
        ALLOW,
    )
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="governance denied"
    )


@pytest.mark.parametrize("count", [MAX_BINARY_BYTES // 2, MAX_BINARY_BYTES // 2 + 1])
def test_hosts_enforce_raw_octet_budget_before_dispatch(tmp_path, count):
    source, artifact, policy = compile_program(
        tmp_path,
        f"""import "thirst::collections" as seq
glass accept(first: Bytes, second: Bytes) requires true {{ pour "accepted" }}
drink packet: Bytes = seq.bytes([255]) * {count}
accept(packet, packet)
""",
        ALLOW,
    )
    allowed = count * 2 == MAX_BINARY_BYTES
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=0 if allowed else 2,
        output="accepted\n" if allowed else "",
        error=None if allowed else "governance denied",
    )

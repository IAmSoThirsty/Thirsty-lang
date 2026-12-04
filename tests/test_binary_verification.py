"""Independently verify real archived binary admissions from both hosts."""

import json
import sqlite3
from hashlib import sha256
from shutil import copyfile, which

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.core import PolicyParser
from utf.tarl.keystore import ROLE_PROOF_SIGNER, generate
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang.binary_verification import verify_binary_admission
from utf.thirsty_lang.governed_values import (
    governed_call_context,
    project_governed_context,
)

from .test_js_source_modules import launch, write

PAYLOAD = b"\x00\xff\r\n"
WITNESS = "opaque Λ 💧".encode()
AUTHORITY = {
    "authority": "reviewer",
    "authority_subject": "reviewer",
    "authority_authenticated": False,
    "authority_grants": [],
}
CALL = {
    "action": "admit",
    "authority": {"subject": "reviewer", "authenticated": False, "grants": []},
    "arguments": {"packet": {"parts": [None], "a/b~c": None}, "purpose": "sample"},
}
CONDITION = 'action == "admit" and VALUE_OR(purpose, "") == "sample"'
RULES = f"""when action == "import" and VALUE_OR(target, "") == "thirst::fs" => ALLOW
when action == "read" and VALUE_OR(target, "") in ["thirst::fs.read_bytes:packet.bin", "thirst::fs.read_bytes:witness.bin"] => ALLOW
when {CONDITION} => ALLOW
when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW
when true => DENY
"""
PROGRAM = """import "thirst::fs" as fs
glass admit(packet, purpose: String) -> Int effects [] requires purpose == "sample" {
    return packet.parts[0][1]
}
pour admit({"parts": [fs.read_bytes("packet.bin")], "a/b~c": fs.read_bytes("witness.bin")}, "sample")
"""


def verification_files(root):
    call = write(root / "call.json", json.dumps(CALL))
    policy = write(root / "policy.tarl", RULES)
    packet = root / "packet.bin"
    witness = root / "witness.bin"
    packet.write_bytes(PAYLOAD)
    witness.write_bytes(WITNESS)
    return {
        "policy": policy,
        "call": call,
        "files": [("/packet/parts/0", packet), ("/packet/a~1b~0c", witness)],
    }


def run_id_and_checkpoint(archive_path, before=()):
    with TarlAuditArchive(str(archive_path), create=False, read_only=True) as archive:
        proofs = [
            proof
            for proof in archive.query()
            if proof.matched_condition == CONDITION
            and proof.launch_binding
            and proof.launch_binding.run_id not in before
        ]
        assert len(proofs) == 1
        return proofs[0].launch_binding.run_id, archive.head_hash()


def cli(root, kwargs, **expected):
    files = [
        value
        for pointer, path in kwargs["files"]
        for value in ("--binary", pointer, path)
    ]
    return launch(
        root,
        "verify-binary-admission",
        "--audit-db",
        kwargs["audit_db"],
        "--checkpoint",
        kwargs["checkpoint"],
        "--run-id",
        kwargs["run_id"],
        "--policy",
        kwargs["policy"],
        "--call",
        kwargs["call"],
        *files,
        **expected,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_cli_verifies_real_archive_prefix_and_denies_replacements(tmp_path, host):
    if host == "run-js" and not which("node"):
        pytest.skip("Requires Node to produce a verified Node archive")
    root = tmp_path / "guest"
    root.mkdir()
    config = verification_files(root)
    source = write(root / "entry.thirsty", PROGRAM)
    if host == "run-js":
        launch(root, "build", source, "--policy", config["policy"])
        source = source.with_suffix(".js")
    audit_db = tmp_path / "archive.sqlite3"
    args = (
        host,
        source,
        "--policy",
        config["policy"],
        "--authority",
        "reviewer",
        "--audit-db",
        audit_db,
        "--require-audit",
    )
    launch(root, *args, output="255\n")
    run_id, head = run_id_and_checkpoint(audit_db)
    checkpoint = write(tmp_path / "retained-head.txt", head + "\n")
    config.update(audit_db=audit_db, checkpoint=checkpoint, run_id=run_id)

    before = audit_db.read_bytes()
    result = json.loads(cli(root, config).stdout)
    assert result["verified"] and result["checkpoint"] == head
    assert result["launch"]["run_id"] == run_id
    assert result["launch"]["host"] == ("node" if host == "run-js" else "reference")
    assert result["entry_hash"].startswith("sha256:") and result["entry_hash"] != head
    assert audit_db.read_bytes() == before and WITNESS not in before

    packet = root / "packet.bin"
    packet.write_bytes(PAYLOAD[:-1] + b"?")
    cli(root, config, code=1, output="", error="no matching governed allow")
    packet.write_bytes(PAYLOAD)

    launch(root, *args, output="255\n")
    later_run, later_head = run_id_and_checkpoint(audit_db, before=(run_id,))
    assert later_head != head
    assert verify_binary_admission(**config) == result
    with pytest.raises(ValueError, match="No matching governed ALLOW"):
        verify_binary_admission(**{**config, "run_id": later_run})

    different_policy = write(
        tmp_path / "different.tarl", RULES + "# different source\n"
    )
    different_call = write(
        tmp_path / "different.json",
        json.dumps({**CALL, "authority": {**CALL["authority"], "subject": "other"}}),
    )
    for altered in ({"policy": different_policy}, {"call": different_call}):
        with pytest.raises(ValueError, match="No matching governed ALLOW"):
            verify_binary_admission(**{**config, **altered})

    bogus = write(tmp_path / "bogus-head.txt", "sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="checkpoint was not reached"):
        verify_binary_admission(**{**config, "checkpoint": bogus})

    damaged = tmp_path / "damaged.sqlite3"
    copyfile(audit_db, damaged)
    with sqlite3.connect(damaged) as connection:
        connection.execute(
            "UPDATE proofs SET proof_json = proof_json || ' ' WHERE id = (SELECT min(id) FROM proofs)"
        )
    with pytest.raises(ValueError, match="Invalid TARL chain link"):
        verify_binary_admission(**{**config, "audit_db": damaged})


def test_historical_denial_is_not_an_admission(tmp_path):
    config = verification_files(tmp_path)
    config["policy"].write_text(
        RULES.replace(f"{CONDITION} => ALLOW", f"{CONDITION} => DENY"), encoding="utf-8"
    )
    source = write(tmp_path / "entry.thirsty", PROGRAM)
    audit_db = tmp_path / "archive.sqlite3"
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        config["policy"],
        "--authority",
        "reviewer",
        "--audit-db",
        audit_db,
        "--require-audit",
        code=2,
        output="",
    )
    run_id, head = run_id_and_checkpoint(audit_db)
    checkpoint = write(tmp_path / "head.txt", head)
    with pytest.raises(ValueError, match="No matching governed ALLOW"):
        verify_binary_admission(
            **config, audit_db=audit_db, checkpoint=checkpoint, run_id=run_id
        )


def test_signed_admission_requires_a_public_proof_signer_key(tmp_path):
    config = verification_files(tmp_path)
    identity = "sha256-" + sha256(b"synthetic launch fixture").hexdigest()
    binding = LaunchBinding.new("reference", identity, entry=identity)
    key = generate("proof-fixture", ROLE_PROOF_SIGNER)
    public_path = tmp_path / "proof.pub"
    key.public_only().write(str(public_path))
    archive_path = tmp_path / "archive.sqlite3"
    runtime = TarlRuntime(PolicyParser.parse(RULES), launch_binding=binding)
    assert runtime.ensure_context_schema()
    projection = project_governed_context(
        {"packet": {"parts": [PAYLOAD], "a/b~c": WITNESS}, "purpose": "sample"}
    )
    try:
        with TarlAuditArchive(str(archive_path)) as archive:
            runtime.set_archive(archive).set_ed25519_signing_key(
                key.key_id, key.private_bytes()
            )
            runtime.evaluate_with_proof(
                governed_call_context("admit", projection, AUTHORITY)
            )
            head = archive.head_hash()
    finally:
        runtime.shutdown()
    config.update(
        audit_db=archive_path,
        checkpoint=write(tmp_path / "head.txt", head),
        run_id=binding.run_id,
    )
    with pytest.raises(ValueError, match="failed TARL proof verification"):
        verify_binary_admission(**config)
    result = verify_binary_admission(**config, ed25519_key_files=(public_path,))
    assert result["verified"] and result["entry_hash"] == head
    wrong_role = write(
        tmp_path / "authority.pub",
        json.dumps({**key.to_dict(), "role": "authority-issuer"}),
    )
    with pytest.raises(ValueError, match="public Ed25519 proof-signer"):
        verify_binary_admission(**config, ed25519_key_files=(wrong_role,))


@pytest.mark.parametrize(
    ("pointer", "error"),
    [
        ("/packet/parts/00", "existing argument"),
        ("/packet/a~2b", "JSON Pointer"),
        ("/packet", "null placeholder"),
        ("/packet/parts/0", "distinct null placeholder"),
    ],
)
def test_malformed_pointer_fails_before_audit_lookup(tmp_path, pointer, error):
    config = verification_files(tmp_path)
    config["files"].append((pointer, tmp_path / "packet.bin"))
    with pytest.raises(ValueError, match=error):
        verify_binary_admission(
            **config,
            audit_db=tmp_path / "missing.sqlite3",
            checkpoint=write(tmp_path / "head.txt", "sha256:" + "0" * 64),
            run_id="0" * 32,
        )
    assert not (tmp_path / "missing.sqlite3").exists()


def test_verification_does_not_create_a_missing_archive(tmp_path):
    config = verification_files(tmp_path)
    absent = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError, match="unable to open"):
        verify_binary_admission(
            **config,
            audit_db=absent,
            checkpoint=write(tmp_path / "head.txt", "sha256:" + "0" * 64),
            run_id="0" * 32,
        )
    assert not absent.exists()


TUPLE_CALL = {
    **CALL,
    "arguments": {"packet": [None, [{"a/b~c": [None]}]], "purpose": "sample"},
    "tuple_paths": ["/packet", "/packet/1/0/a~1b~0c"],
}
TUPLE_PROGRAM = """import "thirst::collections" as collections
import "thirst::fs" as fs

glass admit(packet: Tuple, purpose: String) -> Int effects [] requires purpose == "sample" {
    return packet[0][1]
}

drink inner = collections.tuple([fs.read_bytes("witness.bin")])
drink outer = collections.tuple([fs.read_bytes("packet.bin"), [{"a/b~c": inner}]])
pour admit(outer, "sample")
"""


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_cli_verifies_nested_tuples_from_real_archives(tmp_path, host):
    if host == "run-js" and not which("node"):
        pytest.skip("Node is required to capture a governed tuple admission")
    root = tmp_path / "guest"
    root.mkdir()
    config = verification_files(root)
    call = config["call"]
    policy = config["policy"]
    call.write_text(json.dumps(TUPLE_CALL), encoding="utf-8")
    policy.write_text(
        'when action == "import" and VALUE_OR(target, "") == "thirst::collections" => ALLOW\n'
        + RULES,
        encoding="utf-8",
    )
    source = write(root / "entry.thirsty", TUPLE_PROGRAM)
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        source = source.with_suffix(".js")
    archive = tmp_path / "archive.sqlite3"
    launch(
        root,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "reviewer",
        "--audit-db",
        archive,
        "--require-audit",
        output="255\n",
    )
    run_id, head = run_id_and_checkpoint(archive)
    config.update(
        audit_db=archive,
        checkpoint=write(tmp_path / "head.txt", head),
        run_id=run_id,
        files=[
            ("/packet/0", root / "packet.bin"),
            ("/packet/1/0/a~1b~0c/0", root / "witness.bin"),
        ],
    )
    before = archive.read_bytes()
    result = json.loads(cli(root, config).stdout)
    assert result["verified"] and result["launch"]["run_id"] == run_id

    # Path order has no bearing on the reconstructed native values.
    call.write_text(
        json.dumps({**TUPLE_CALL, "tuple_paths": TUPLE_CALL["tuple_paths"][::-1]}),
        encoding="utf-8",
    )
    assert verify_binary_admission(**config) == result

    # Without the inner annotation the same data projects as a list at that slot.
    for paths in ([], ["/packet"], ["/packet/1/0/a~1b~0c"]):
        call.write_text(
            json.dumps({**TUPLE_CALL, "tuple_paths": paths}), encoding="utf-8"
        )
        cli(root, config, code=1, output="", error="no matching governed allow")

    call.write_text(json.dumps(TUPLE_CALL), encoding="utf-8")
    (root / "witness.bin").write_bytes(WITNESS[::-1])
    cli(root, config, code=1, output="", error="no matching governed allow")
    assert archive.read_bytes() == before


@pytest.mark.parametrize(
    ("paths", "error"),
    [
        (None, "bounded list of JSON Pointers"),
        ("/packet/parts", "bounded list of JSON Pointers"),
        ([True], "Invalid argument JSON Pointer"),
        ([""], "Invalid argument JSON Pointer"),
        (["/packet/parts~2"], "Invalid argument JSON Pointer"),
        (["/packet/parts/00"], "existing argument value"),
        (["/packet/missing"], "existing argument value"),
        (["/packet/parts/0"], "select a JSON array"),
        (["/packet"], "select a JSON array"),
        (["/packet/parts", "/packet/parts"], "Duplicate JSON Pointer"),
    ],
)
def test_invalid_tuple_paths_fail_before_opening_input_files(tmp_path, paths, error):
    config = verification_files(tmp_path)
    config["call"].write_text(
        json.dumps({**CALL, "tuple_paths": paths}), encoding="utf-8"
    )
    config["files"] = [("/packet/parts/0", tmp_path / "missing.bin")]
    archive = tmp_path / "missing.sqlite3"
    with pytest.raises(ValueError, match=error):
        verify_binary_admission(
            **config,
            audit_db=archive,
            checkpoint=write(tmp_path / "head.txt", "sha256:" + "0" * 64),
            run_id="0" * 32,
        )
    assert not archive.exists()

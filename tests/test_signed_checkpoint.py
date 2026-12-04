"""Exercise signing and verification of real binary admission archive prefixes."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from shutil import which

import pytest

from utf.tarl.checkpoint import read_audit_checkpoint, sign_archive_checkpoint
from utf.tarl.keystore import ROLE_AUDIT_CHECKPOINT, ROLE_PROOF_SIGNER, generate

from .test_binary_verification import PROGRAM, run_id_and_checkpoint, verification_files
from .test_js_source_modules import launch, write

ARCHIVE_ID = "packet-review.test"


def tarl(root, *args, code=0):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-X",
            "utf8",
            "-B",
            "-m",
            "utf.tarl.cli",
            *map(str, args),
        ],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == code, result
    return result


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_signed_checkpoint_is_portable_across_real_host_archives(tmp_path, host):
    if host == "run-js" and not which("node"):
        pytest.skip("Requires Node for a verified Node proof archive")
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
    private = tmp_path / "checkpoint.key"
    public = private.with_suffix(".key.pub")
    checkpoint = tmp_path / "checkpoint.json"
    tarl(
        root,
        "keygen",
        "audit-checkpoint",
        "--key-id",
        "checkpoint-test",
        "--out",
        private,
        "--pub",
        public,
    )
    captured = audit_db.read_bytes()
    sign_args = (
        "audit",
        "checkpoint",
        "--db",
        audit_db,
        "--sign-with",
        private,
        "--archive-id",
        ARCHIVE_ID,
        "--out",
        checkpoint,
    )
    tarl(root, *sign_args)
    document = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert document["head"] == head and document["records"] > 0
    assert audit_db.read_bytes() == captured
    tarl(root, *sign_args, code=1)
    assert json.loads(checkpoint.read_text(encoding="utf-8")) == document

    audit_options = (
        "audit",
        "verify-chain",
        "--db",
        audit_db,
        "--checkpoint",
        checkpoint,
        "--checkpoint-key",
        public,
        "--archive-id",
        ARCHIVE_ID,
        "--json",
    )
    assert json.loads(tarl(root, *audit_options).stdout)["valid"]
    binary_run = (
        "verify-binary-admission",
        "--audit-db",
        audit_db,
        "--checkpoint",
        checkpoint,
        "--checkpoint-key",
        public,
        "--archive-id",
        ARCHIVE_ID,
        "--run-id",
        run_id,
        "--policy",
        config["policy"],
        "--call",
        config["call"],
        *(
            value
            for pointer, path in config["files"]
            for value in ("--binary", pointer, path)
        ),
    )
    answer = json.loads(launch(root, *binary_run).stdout)
    assert answer["checkpoint"] == head and answer["verified"]

    launch(root, *args, output="255\n")
    assert not json.loads(tarl(root, *audit_options, code=1).stdout)["valid"]
    assert json.loads(launch(root, *binary_run).stdout) == answer

    altered = {**document, "records": document["records"] + 1}
    checkpoint.write_text(json.dumps(altered), encoding="utf-8")
    launch(
        root, *binary_run, code=1, output="", error="invalid audit checkpoint signature"
    )


def test_checkpoint_rejects_wrong_role_scope_key_and_damaged_chain(tmp_path):
    audit_db = tmp_path / "archive.sqlite3"
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    entry = write(tmp_path / "entry.thirsty", 'pour "proof"\n')
    launch(
        tmp_path,
        "run",
        entry,
        "--policy",
        policy,
        "--authority",
        "reviewer",
        "--audit-db",
        audit_db,
        "--require-audit",
        output="proof\n",
    )
    private = tmp_path / "signer.key"
    public = tmp_path / "signer.pub"
    key = generate("checkpoint-test", ROLE_AUDIT_CHECKPOINT)
    key.write(str(private), include_private=True)
    key.public_only().write(str(public))
    document = sign_archive_checkpoint(audit_db, ARCHIVE_ID, private)
    signed = write(tmp_path / "signed.json", json.dumps(document))
    signed_head = read_audit_checkpoint(
        signed, public_key=public, archive_id=ARCHIVE_ID
    )
    assert signed_head == (document["head"], document["records"])
    with pytest.raises(ValueError, match="archive or key"):
        read_audit_checkpoint(signed, public_key=public, archive_id="different")
    with pytest.raises(ValueError, match="requires a public key and archive ID"):
        read_audit_checkpoint(signed, public_key=public)
    wrong_public = tmp_path / "wrong.pub"
    generate("checkpoint-test", ROLE_AUDIT_CHECKPOINT).public_only().write(
        str(wrong_public)
    )
    with pytest.raises(ValueError, match="signature"):
        read_audit_checkpoint(signed, public_key=wrong_public, archive_id=ARCHIVE_ID)
    wrong_role = tmp_path / "proof.key"
    generate("proof-test", ROLE_PROOF_SIGNER).write(
        str(wrong_role), include_private=True
    )
    with pytest.raises(ValueError, match="requested kind"):
        sign_archive_checkpoint(audit_db, ARCHIVE_ID, wrong_role)
    with closing(sqlite3.connect(audit_db)) as connection, connection:
        connection.execute(
            "UPDATE proofs SET proof_json = proof_json || ' ' WHERE id = (SELECT min(id) FROM proofs)"
        )
    with pytest.raises(ValueError, match="tampered"):
        sign_archive_checkpoint(audit_db, ARCHIVE_ID, private)


@pytest.mark.skipif(os.name != "posix", reason="POSIX private key permissions")
def test_signing_checks_private_file_mode_on_the_open_descriptor(tmp_path):
    private = tmp_path / "signer.key"
    generate("checkpoint-test", ROLE_AUDIT_CHECKPOINT).write(
        str(private), include_private=True
    )
    private.chmod(0o644)
    with pytest.raises(ValueError, match="owner-only"):
        sign_archive_checkpoint(tmp_path / "unused.sqlite3", ARCHIVE_ID, private)

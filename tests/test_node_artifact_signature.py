"""Exact release signatures on the installed governed Node build and launch paths."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from utf.tarl import keystore
from utf.tarl.authority import AuthorityIssuer
from utf.thirsty_lang.artifact_signature import (
    prepare_signature,
    signature_path,
    verify_signature,
)
from utf.thirsty_lang.shield import stdout_grant

PROGRAM = 'module status: governed\npour "ready"\n'
POLICY = (
    'when action == "write" and target == "stdout" and authority == "worker" => ALLOW\n'
    "when true => DENY\n"
)


@pytest.fixture
def sandbox(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    env = {**os.environ, "THIRSTY_SHIELD_STATE_DIR": str(tmp_path / "ledger")}
    source = project / "status.thirsty"
    policy = project / "stdout.tarl"
    source.write_text(PROGRAM, encoding="utf-8")
    policy.write_text(POLICY, encoding="utf-8")

    def command(*args, package="thirsty_lang", cwd=project):
        return subprocess.run(
            [sys.executable, "-B", "-m", f"utf.{package}.cli", *map(str, args)],
            cwd=cwd,
            env=env,
            capture_output=True,
            timeout=45,
        )

    return command, source, policy


def _ok(process):
    assert process.returncode == 0, process.stderr
    return process.stdout


def _refused(process, detail):
    assert process.returncode == 1, (process.returncode, process.stdout, process.stderr)
    assert process.stdout == b""
    assert detail in process.stderr


def _new_signer(directory, key_id="release", role=keystore.ROLE_ARTIFACT_SIGNER):
    private = directory / "key.json"
    public = directory / "key.pub.json"
    key = keystore.generate(key_id, role)
    key.write(str(private), include_private=True)
    key.public_only().write(str(public))
    return private, public


def _signed_build(sandbox):
    command, source, policy = sandbox
    directory = source.parent.parent
    private = directory / "release.json"
    public = directory / "release.pub.json"
    _ok(
        command(
            "keygen",
            "artifact-signer",
            "--key-id",
            "release",
            "--out",
            private,
            "--pub",
            public,
            package="tarl",
        )
    )
    _ok(command("build", source, "--policy", policy, "--artifact-signing-key", private))
    return source.with_suffix(".js"), public


def _require_node():
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for installed artifact launch")


def test_signed_build_authenticates_detached_and_runs_with_policy(sandbox):
    _require_node()
    command, _, policy = sandbox
    artifact, public = _signed_build(sandbox)
    delivery = artifact.parent.parent / "delivery"
    delivery.mkdir()
    delivered = Path(shutil.copy2(artifact, delivery))
    shutil.copy2(signature_path(artifact), delivery)
    receipt = json.loads(
        _ok(
            command("verify-js", delivered, "--artifact-key-file", public, cwd=delivery)
        )
    )
    assert receipt["key_id"] == "release"
    assert receipt["sha256"] == hashlib.sha256(delivered.read_bytes()).hexdigest()

    launch = ["run-js", artifact, "--policy", policy, "--authority", "worker"]
    assert _ok(command(*launch, "--artifact-key-file", public)) == b"ready\n"
    unauthorized = command(*launch[:-1], "reader", "--artifact-key-file", public)
    assert (unauthorized.returncode, unauthorized.stdout) == (2, b"")
    assert b"denied" in unauthorized.stderr
    policy.write_text("when true => DENY\n", encoding="utf-8")
    _refused(command(*launch, "--artifact-key-file", public), b"does not match")


def test_signed_launch_checks_signature_before_audit_creation(sandbox):
    command, _, policy = sandbox
    artifact, public = _signed_build(sandbox)
    other = public.parent / "other"
    other.mkdir()
    _, wrong = _new_signer(other)
    db = other / "archive.sqlite3"
    launch = ["run-js", artifact, "--policy", policy, "--authority", "worker"]
    _refused(
        command(*launch, "--artifact-key-file", wrong, "--audit-db", db),
        b"Invalid governed Node artifact signature",
    )
    assert not db.exists()
    _refused(command("verify-js", artifact, "--artifact-key-file", wrong), b"Invalid")

    _, wrong_role = _new_signer(other, role=keystore.ROLE_PROOF_SIGNER)
    _refused(
        command("verify-js", artifact, "--artifact-key-file", wrong_role),
        b"artifact-signer key",
    )
    _refused(
        command(
            "verify-js",
            artifact,
            "--artifact-key-file",
            public.with_name("release.json"),
        ),
        b"artifact-signer key",
    )


def test_required_signature_rejects_unsigned_build_while_legacy_launch_works(sandbox):
    _require_node()
    command, source, policy = sandbox
    _, public = _new_signer(source.parent.parent)
    _ok(command("build", source, "--policy", policy))
    artifact = source.with_suffix(".js")
    assert not signature_path(artifact).exists()
    launch = ["run-js", artifact, "--policy", policy, "--authority", "worker"]
    _refused(command(*launch, "--artifact-key-file", public), b".sig.json")
    assert _ok(command(*launch)) == b"ready\n"


def test_signed_artifact_and_sidecar_reject_edits_and_substitutions(sandbox):
    command, source, policy = sandbox
    artifact, public = _signed_build(sandbox)
    sidecar = signature_path(artifact)
    original = sidecar.read_bytes()
    code = artifact.read_bytes()
    verify = ["verify-js", artifact, "--artifact-key-file", public]

    artifact.write_bytes(code + b"\n// delivery note\n")
    _refused(command(*verify), b"signed SHA-256")
    cert = verify_signature(artifact, public, captured_code=code)
    assert cert["sha256"] == hashlib.sha256(code).hexdigest()
    artifact.write_bytes(code)

    doc = json.loads(original)
    doc["signature"] = ("0" if doc["signature"][0] != "0" else "1") + doc["signature"][
        1:
    ]
    sidecar.write_text(json.dumps(doc), encoding="utf-8")
    _refused(command(*verify), b"Invalid governed Node artifact signature")
    sidecar.write_bytes(original.replace(b"{", b'{"key_id":"release",', 1))
    _refused(command(*verify), b"duplicate key")
    sidecar.write_bytes(original)

    source.write_text(PROGRAM.replace("ready", "changed"), encoding="utf-8")
    _ok(command("build", source, "--policy", policy))
    _refused(command(*verify), b"signed SHA-256")


def test_bad_signing_key_fails_before_emitting_output(sandbox):
    command, source, policy = sandbox
    key, public = _new_signer(source.parent.parent)
    arguments = ["build", source, "--policy", policy, "--artifact-signing-key"]
    # Exercise key-role validation separately from the permission check.
    if os.name == "posix":
        public.chmod(0o600)
    _refused(command(*arguments, public), b"artifact-signer key")
    doc = json.loads(key.read_bytes())
    alien = keystore.generate("release", keystore.ROLE_ARTIFACT_SIGNER)
    doc["public_key"] = alien.public_key_hex
    key.write_text(json.dumps(doc), encoding="utf-8")
    _refused(command(*arguments, key), b"key halves do not match")
    _refused(command(*arguments, key, "--allow-governance-loss"), b"policy-bound Node")
    assert not source.with_suffix(".manifest.json").exists()
    assert not source.with_suffix(".js").exists()
    assert not signature_path(source.with_suffix(".js")).exists()


def test_signed_build_never_overwrites_a_signing_key_at_an_output_path(sandbox):
    command, source, policy = sandbox
    key = keystore.generate("release", keystore.ROLE_ARTIFACT_SIGNER)
    path = source.with_suffix(".js")
    key.write(str(path), include_private=True)
    original = path.read_bytes()
    _refused(
        command("build", source, "--policy", policy, "--artifact-signing-key", path),
        b"cannot replace its signing key",
    )
    assert path.read_bytes() == original
    assert not source.with_suffix(".manifest.json").exists()
    assert not signature_path(path).exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions required")
def test_private_signing_key_requires_owner_only_permissions(tmp_path):
    key, _ = _new_signer(tmp_path)
    key.chmod(0o644)
    with pytest.raises(ValueError, match="owner-only"):
        prepare_signature(b"governed artifact", key)


def test_signed_shield_retains_separate_one_use_effect_authority(sandbox):
    _require_node()
    command, source, policy = sandbox
    text = 'module status: governed\nshield {\n    pour "ready"\n}\n'
    source.write_text(text, encoding="utf-8")
    artifact, public = _signed_build(sandbox)
    issuer_key = keystore.generate("issuer", keystore.ROLE_AUTHORITY_ISSUER)
    issuer = AuthorityIssuer(issuer_key.key_id, issuer_key.private_bytes())
    issuer_path = public.with_name("issuer.pub.json")
    issuer_key.public_only().write(str(issuer_path))
    token = public.with_name("authority.json")
    claim = issuer.issue(
        "worker", [stdout_grant(text, (2, 1), "ready")], ttl_seconds=300
    )
    token.write_text(claim.to_json(), encoding="utf-8")

    signed_launch = [
        "run-js",
        artifact,
        "--policy",
        policy,
        "--artifact-key-file",
        public,
    ]
    ungranted = command(*signed_launch)
    assert (ungranted.returncode, ungranted.stdout) == (2, b"")
    launch = [
        *signed_launch,
        "--authority-key-file",
        issuer_path,
        "--authority-token",
        token,
    ]
    sidecar = signature_path(artifact)
    original = sidecar.read_bytes()
    sidecar.write_bytes(b"{}")
    _refused(command(*launch), b"Invalid governed Node artifact signature envelope")
    assert not (public.parent / "ledger").exists()
    sidecar.write_bytes(original)
    assert _ok(command(*launch)) == b"ready\n"
    spent = command(*launch)
    assert (spent.returncode, spent.stdout) == (2, b"")
    assert b"already spent" in spent.stderr

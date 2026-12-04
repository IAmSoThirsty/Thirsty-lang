"""Ordinary Node effects can require the reference TARL decision archive."""

import json
import shutil
import sqlite3
from contextlib import closing

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.launch_binding import LaunchBinding
from utf.thirsty_lang.package_manager import content_integrity, runtime_integrity

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

ALLOW_STDOUT = (
    'when authority == "reviewer" and action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


@pytest.fixture
def program(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for installed audit verification")
    guest = tmp_path / "guest"
    payload = "synthetic stdout body excluded from the archive"
    entry = write(
        guest / "app.thirsty", f'module audit_demo: governed\npour "{payload}"\n'
    )
    policy = write(guest / "policy.tarl", ALLOW_STDOUT)
    launch(guest, "build", entry, "--policy", policy)
    return entry, policy, payload


def test_node_and_reference_append_to_one_reviewable_chain(tmp_path, program):
    entry, policy, payload = program
    archive_path = tmp_path / "operator #1.sqlite3"
    switches = ("--audit-db", archive_path, "--require-audit", "--policy", policy)
    width = 0
    bindings = set()
    for host, source in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            entry.parent,
            host,
            source,
            *switches,
            "--authority",
            "reviewer",
            output=payload + "\n",
        )
        with TarlAuditArchive(str(archive_path), create=False) as archive:
            rows = archive.query(verdict="ALLOW")
            new_bindings = {row.launch_binding for row in rows} - bindings
            assert len(new_bindings) == 1
            (binding,) = new_bindings
            assert binding is not None
            assert binding.host == ("reference" if host == "run" else "node")
            assert binding.entry_integrity == content_integrity(entry.read_bytes())
            assert binding.runtime_integrity == runtime_integrity()
            assert binding.lock_integrity is None
            if host == "run-js":
                assert binding.artifact_integrity == content_integrity(
                    source.read_bytes()
                )
            else:
                assert binding.artifact_integrity is None
            bindings.add(binding)
            assert archive.count(verdict="ALLOW") > width
            width = archive.count(verdict="ALLOW")
    launch(
        entry.parent,
        "run-js",
        entry.with_suffix(".js"),
        *switches,
        "--authority",
        "other",
        code=2,
        error="Governance denied",
    )
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert archive.count(verdict="ALLOW") == width
        assert archive.count(verdict="DENY") == 1
        assert archive.verify_chain().valid
        (denied,) = archive.query(verdict="DENY")
        assert denied.launch_binding is not None
        assert denied.launch_binding.host == "node"
        assert denied.launch_binding not in bindings
        assert denied.launch_binding.artifact_integrity == content_integrity(
            entry.with_suffix(".js").read_bytes()
        )
        assert all(payload not in proof.to_json() for proof in archive.query())


def test_audited_locked_cli_launches_record_the_checked_lock(tmp_path, program):
    entry, policy, payload = program
    launch(entry.parent, "lock")
    launch(entry.parent, "build", entry, "--policy", policy, "--locked")
    lock = json.loads(entry.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    expected = lock["build"]["project_lock"]["integrity"]
    archive_path = tmp_path / "locked.sqlite3"
    for host, target in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            entry.parent,
            host,
            target,
            "--policy",
            policy,
            "--authority",
            "reviewer",
            "--locked",
            "--audit-db",
            archive_path,
            "--require-audit",
            output=(
                "Lockfile verified. Content integrity checks enabled.\n"
                + payload
                + "\n"
                if host == "run"
                else payload + "\n"
            ),
        )
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        proofs = archive.query()
        assert proofs
        assert all(
            row.launch_binding is not None
            and row.launch_binding.lock_integrity == expected
            for row in proofs
        )
        assert archive.verify_chain().valid


@pytest.mark.parametrize(
    "metadata", [None, '{"schema":"thirsty.launch.v1"}', "reference"]
)
def test_archive_broker_denies_missing_or_invalid_launch_binding(
    tmp_path, monkeypatch, metadata
):
    archive_path = tmp_path / "valid.sqlite3"
    TarlAuditArchive(str(archive_path)).close()
    monkeypatch.setenv("THIRSTY_JS_AUDIT_DB", str(archive_path))
    monkeypatch.setenv("THIRSTY_JS_REQUIRE_AUDIT", "1")
    if metadata is None:
        monkeypatch.delenv("THIRSTY_JS_LAUNCH_BINDING", raising=False)
    else:
        if metadata == "reference":
            digest = content_integrity(b"test source")
            metadata = json.dumps(
                LaunchBinding.new("reference", digest, entry=digest).to_dict()
            )
        monkeypatch.setenv("THIRSTY_JS_LAUNCH_BINDING", metadata)

    status, output, error = exchange(envelope(ALLOW_STDOUT, subject="reviewer"))
    assert (status, output) == (2, b"")
    assert "invalid Node audit launch binding" in error
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert archive.count() == 0


def test_required_node_audit_denies_when_an_append_fails(tmp_path, program):
    entry, policy, payload = program
    archive_path = tmp_path / "unavailable.sqlite3"
    TarlAuditArchive(str(archive_path)).close()
    with closing(sqlite3.connect(archive_path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER refuse_append BEFORE INSERT ON proofs "
            "BEGIN SELECT RAISE(ABORT, 'test archive unavailable'); END"
        )
    args = (
        "run-js",
        entry.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "reviewer",
        "--audit-db",
        archive_path,
    )
    launch(entry.parent, *args, "--require-audit", code=2, error="Governance denied")
    launch(entry.parent, *args, output=payload + "\n")
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert archive.count() == 0


def test_broker_cannot_create_an_archive_that_disappears(tmp_path, monkeypatch):
    missing = tmp_path / "missing.sqlite3"
    monkeypatch.setenv("THIRSTY_JS_AUDIT_DB", str(missing))
    monkeypatch.setenv("THIRSTY_JS_REQUIRE_AUDIT", "1")
    with pytest.raises(sqlite3.OperationalError):
        TarlAuditArchive(str(missing), create=False)
    status, output, error = exchange(envelope(ALLOW_STDOUT, subject="reviewer"))
    assert (status, output) == (2, b"")
    assert "audit archive unavailable" in error
    assert not missing.exists()


def test_node_audit_is_host_selected_and_outside_guest_files(
    tmp_path, monkeypatch, program
):
    entry, policy, payload = program
    args = (
        "run-js",
        entry.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "reviewer",
    )
    inherited = tmp_path / "inherited.sqlite3"
    monkeypatch.setenv("thirsty_js_audit_db", str(inherited))
    monkeypatch.setenv("thirsty_js_launch_binding", "stale inherited binding")
    monkeypatch.setenv("THIRSTY_JS_REQUIRE_AUDIT", "1")
    launch(entry.parent, *args, output=payload + "\n")
    assert not inherited.exists()
    launch(
        entry.parent,
        *args,
        "--require-audit",
        code=1,
        error="--require-audit requires --audit-db",
    )
    prohibited = entry.parent / "guest.sqlite3"
    launch(
        entry.parent,
        *args,
        "--audit-db",
        prohibited,
        code=1,
        error="outside the launch directory",
    )
    assert not prohibited.exists()


def test_node_shield_requires_its_operator_archive_setup(tmp_path, program):
    entry, policy, _ = program
    shield = write(
        entry.parent / "shield.thirsty",
        'module protected: governed\nshield { pour "ready" }\n',
    )
    launch(entry.parent, "build", shield, "--policy", policy)
    launch(
        entry.parent,
        "run-js",
        shield.with_suffix(".js"),
        "--policy",
        policy,
        "--audit-db",
        tmp_path / "archive.sqlite3",
        "--require-audit",
        code=1,
        error="shield-renew --audit-db",
    )

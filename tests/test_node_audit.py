"""Ordinary Node effects can require the reference TARL decision archive."""

import shutil
import sqlite3
from contextlib import closing

import pytest

from utf.tarl.archive import TarlAuditArchive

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
        assert all(payload not in proof.to_json() for proof in archive.query())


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

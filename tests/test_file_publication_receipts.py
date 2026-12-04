"""Exercise durable atomic file publication receipts on installed hosts."""

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager

import pytest

from utf.tarl.archive import FilePublicationReceipt, TarlAuditArchive
from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.file_output import write_file_atomic
from utf.thirsty_lang.stdout_audit import PublicationDispatch

from .test_js_source_modules import launch, write

TEXT = "café private report ☕\\n"
PAYLOAD = "café private report ☕\n"
POLICY = (
    'when action == "import" and target == "thirst::fs" => ALLOW\n'
    'when action == "write" and STARTS_WITH(target, "thirst::fs.write_file_atomic:") => ALLOW\n'
    "when true => DENY\n"
)


@pytest.fixture
def program(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node required for portable publication verification")
    guest = tmp_path / "guest"
    destination = write(guest / "reports/private.txt", "previous file")
    entry = write(
        guest / "app.thirsty",
        f'module report: governed\nimport "thirst::fs" as fs\n'
        f'fs.write_file_atomic("reports/private.txt", "{TEXT}")\n',
    )
    policy = write(guest / "policy.tarl", POLICY)
    launch(guest, "build", entry, "--policy", policy)
    return entry, policy, destination


def run(program, db, host, **want):
    entry, policy, _ = program
    launch(
        entry.parent,
        host,
        entry if host == "run" else entry.with_suffix(".js"),
        "--audit-db",
        db,
        "--require-audit",
        "--authority",
        "writer",
        "--policy",
        policy,
        output="",
        **want,
    )


def inspect(db, *args, code=0):
    queried = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.tarl.cli",
            "audit",
            "file-publications",
            "--db",
            str(db),
            "--json",
            *args,
        ],
        capture_output=True,
        encoding="utf-8",
        timeout=45,
    )
    assert queried.returncode == code, queried.stderr
    return json.loads(queried.stdout)


def test_both_hosts_bind_success_to_the_same_destination(tmp_path, program):
    db = tmp_path / "operator.sqlite3"
    _, _, destination = program
    for host in ("run", "run-js"):
        run(program, db, host)
        assert destination.read_bytes() == PAYLOAD.encode("utf-8")
    report = inspect(db)
    receipts = report["receipts"]
    expected = "sha256-" + hashlib.sha256(str(destination).encode()).hexdigest()
    assert report["valid"] and len(receipts) == 2
    assert {item["outcome"] for item in receipts} == {"published"}
    assert {item["destination_integrity"] for item in receipts} == {expected}
    assert len({item["run_id"] for item in receipts}) == 2
    assert PAYLOAD.strip() not in json.dumps(report)
    assert str(destination) not in json.dumps(report)
    with TarlAuditArchive(str(db), create=False) as archive:
        assert archive.verify_chain().valid
        assert archive.stdout_report().valid and not archive.stdout_report().receipts
    checkpoint = write(tmp_path / "checkpoint", report["head"] + "\n")
    assert inspect(db, "--checkpoint", str(checkpoint))["valid"]
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "UPDATE file_publication_events SET outcome = 'uncertain' WHERE phase = 'outcome'"
        )
    assert not inspect(db, "--checkpoint", str(checkpoint), code=1)["valid"]


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("phase", ["intent", "outcome"])
def test_receipt_failure_before_and_after_atomic_publication(
    tmp_path, program, host, phase
):
    db = tmp_path / "operator.sqlite3"
    _, _, destination = program
    TarlAuditArchive(str(db)).close()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER refuse_receipt BEFORE INSERT ON file_publication_events "
            f"WHEN NEW.phase = '{phase}' "
            "BEGIN SELECT RAISE(ABORT, 'simulated journal disk failure'); END"
        )
    if phase == "intent":
        run(program, db, host, code=2, error="Governance denied")
        assert destination.read_bytes() == b"previous file"
        outcomes = []
    else:
        run(program, db, host, code=1)
        assert destination.read_bytes() == PAYLOAD.encode("utf-8")
        outcomes = ["unresolved"]
    report = inspect(db)
    assert report["valid"]
    assert [r["outcome"] for r in report["receipts"]] == outcomes
    assert list(destination.parent.iterdir()) == [destination]


@pytest.mark.parametrize(
    "relative",
    [
        "records.sqlite3",
        "records.sqlite3-wal",
        "records.sqlite3-shm",
        "records.sqlite3-journal",
    ],
)
def test_publication_cannot_replace_its_audit_storage_even_when_optional(
    tmp_path, relative
):
    db = tmp_path / "records.sqlite3"
    entry = write(
        tmp_path / "entry.thirsty",
        'import "thirst::fs" as fs\n'
        f'fs.write_file_atomic("{relative}", "unexpected replacement")\n',
    )
    policy = write(tmp_path / "policy.tarl", POLICY)
    launch(
        tmp_path,
        "run",
        entry,
        "--policy",
        policy,
        "--authority",
        "writer",
        "--audit-db",
        db,
        code=2,
        output="",
        error="replace audit storage",
    )
    with TarlAuditArchive(str(db), create=False) as archive:
        assert archive.verify_chain().valid
        assert archive.file_publication_report().valid
        assert not archive.file_publication_report().receipts
    assert not list(tmp_path.glob(".thirsty-stage-*"))


def test_cancel_after_intent_does_not_dispatch_staged_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    digest = "sha256-" + "a" * 64
    runtime = TarlRuntime(
        PolicyParser.parse("when true => ALLOW"),
        launch_binding=LaunchBinding.new("reference", digest, entry=digest),
    )
    destination = tmp_path / "selected.txt"
    try:
        with TarlAuditArchive(str(tmp_path / "operator.sqlite3")) as archive:
            runtime.set_archive(archive).set_require_audit(True)
            proof = (
                CapabilityBroker(runtime, authority="writer")
                .require("write", str(destination))
                .proof
            )

            @contextmanager
            def final_authorization(path):
                with PublicationDispatch(destination=path) as dispatch:
                    dispatch.prepare(runtime, proof)
                    assert (
                        archive.file_publication_report().receipts[0].outcome
                        == "unresolved"
                    )

                    def cancel(_publish):
                        raise ExecutionStopped("test cancellation after intent", 0)

                    yield cancel

            with pytest.raises(ExecutionStopped, match="cancellation"):
                write_file_atomic(
                    "selected.txt", "staged", publication=final_authorization
                )
            assert not list(tmp_path.glob(".thirsty-stage-*"))
            report = archive.file_publication_report()
            assert report.valid and isinstance(
                report.receipts[0], FilePublicationReceipt
            )
            assert report.receipts[0].outcome == "not_dispatched"
            assert not destination.exists()
    finally:
        runtime.shutdown()


def test_legacy_embedded_archive_is_protected_without_launch_enrollment(
    tmp_path, monkeypatch
):
    from utf.thirsty_lang.cli import _check_source
    from utf.thirsty_lang.interpreter import GovernanceViolation, Interpreter

    monkeypatch.chdir(tmp_path)
    db = tmp_path / "operator.sqlite3"
    runtime = TarlRuntime(PolicyParser.parse("when true => ALLOW"))
    try:
        with TarlAuditArchive(str(db)) as archive, Interpreter() as machine:
            runtime.set_archive(archive)
            machine.attach_tarl(runtime).set_authority("writer")
            program, diagnostics, _ = _check_source(
                'import "thirst::fs" as fs\n'
                'fs.write_file_atomic("ordinary.txt", "allowed")\n'
                'fs.write_file_atomic("operator.sqlite3", "unexpected replacement")\n'
            )
            assert not diagnostics
            with pytest.raises(GovernanceViolation, match="replace audit storage"):
                machine.interpret(program)
            assert (tmp_path / "ordinary.txt").read_bytes() == b"allowed"
            assert archive.verify_chain().valid
            assert not archive.file_publication_report().receipts
            assert not list(tmp_path.glob(".thirsty-stage-*"))
    finally:
        runtime.shutdown()

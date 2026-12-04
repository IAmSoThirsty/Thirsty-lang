"""Verify observed stdout lifecycle through both portable hosts."""

import io
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang.js_policy import _serve
from utf.thirsty_lang.module_system import STDLIB_MODULES
from utf.thirsty_lang.package_manager import content_integrity
from utf.thirsty_lang.stdout_audit import (
    StdoutDispatch,
    StdoutIntentDenied,
    StdoutOutcomeUnavailable,
)

from .test_js_source_modules import launch, write

POLICY = (
    'when authority == "operator" and action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)
FIRST = "first private message"
SECOND = "second private message"


@pytest.fixture
def program(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for portable receipt verification")
    guest = tmp_path / "application"
    entry = write(
        guest / "main.thirsty",
        f'module audit_demo: governed\npour "{FIRST}"\npour "{SECOND}"\n',
    )
    policy = write(guest / "stdout.tarl", POLICY)
    launch(guest, "build", entry, "--policy", policy)
    return entry, policy


def run(program, archive_path, host, authority="operator", **expected):
    entry, policy = program
    launch(
        entry.parent,
        host,
        entry if host == "run" else entry.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        authority,
        "--audit-db",
        archive_path,
        "--require-audit",
        **expected,
    )


def inspect(path, *args, code=0):
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.tarl.cli",
            "audit",
            "stdout",
            "--db",
            str(path),
            "--json",
            *args,
        ],
        capture_output=True,
        encoding="utf-8",
        timeout=45,
    )
    assert proc.returncode == code, proc.stderr
    return json.loads(proc.stdout)


def test_both_hosts_link_one_flushed_receipt_to_each_write(tmp_path, program):
    path = tmp_path / "stdout.sqlite3"
    for host in ("run", "run-js"):
        run(program, path, host, output=f"{FIRST}\n{SECOND}\n")
    run(
        program,
        path,
        "run-js",
        authority="other",
        code=2,
        output="",
        error="Governance denied",
    )
    report = inspect(path)
    assert report["valid"]
    receipts = report["receipts"]
    assert len(receipts) == 4
    assert len({r["dispatch_id"] for r in receipts}) == 4
    assert len({r["run_id"] for r in receipts}) == 2
    assert all(r["outcome"] == "flushed" and r["observed_at"] for r in receipts)
    encoded = json.dumps(report)
    assert FIRST not in encoded and SECOND not in encoded
    with TarlAuditArchive(str(path), create=False) as archive:
        assert archive.verify_chain().valid
    checkpoint = write(tmp_path / "head.txt", report["head"] + "\n")
    assert inspect(path, "--checkpoint", str(checkpoint))["valid"]
    with closing(sqlite3.connect(path)) as conn, conn:
        # Preserve the proof chain while changing an observed output record.
        conn.execute(
            "UPDATE stdout_events SET outcome = 'uncertain' WHERE phase = 'outcome'"
        )
    assert not inspect(path, "--checkpoint", str(checkpoint), code=1)["valid"]
    with TarlAuditArchive(str(path), create=False) as archive:
        assert archive.verify_chain().valid


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("phase", ["intent", "outcome"])
def test_required_receipt_failure_distinguishes_before_and_after_dispatch(
    tmp_path, program, host, phase
):
    path = tmp_path / "failure.sqlite3"
    TarlAuditArchive(str(path)).close()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER fail_receipt BEFORE INSERT ON stdout_events "
            f"WHEN NEW.phase = '{phase}' "
            "BEGIN SELECT RAISE(ABORT, 'simulated journal failure'); END"
        )
    if phase == "intent":
        run(program, path, host, code=2, output="", error="Governance denied")
        expected = []
    else:
        run(program, path, host, code=1, output=FIRST + "\n")
        expected = ["unresolved"]
    report = inspect(path)
    assert report["valid"]
    assert [item["outcome"] for item in report["receipts"]] == expected
    with TarlAuditArchive(str(path), create=False) as archive:
        assert archive.verify_chain().valid


class ShortStdout(io.BytesIO):
    def write(self, data):
        return super().write(data[:2])


def test_short_write_yields_uncertain_receipt(tmp_path, monkeypatch):
    path = tmp_path / "short.sqlite3"
    TarlAuditArchive(str(path)).close()
    digest = content_integrity(b"local fixture")
    binding = LaunchBinding.new("node", digest, artifact=digest)
    monkeypatch.setenv("THIRSTY_JS_AUDIT_DB", str(path))
    monkeypatch.setenv("THIRSTY_JS_REQUIRE_AUDIT", "1")
    monkeypatch.setenv("THIRSTY_JS_LAUNCH_BINDING", json.dumps(binding.to_dict()))
    request = json.dumps(
        {"op": "write", "policy": POLICY, "authority": "operator", "text": FIRST}
    ).encode()
    stdout = ShortStdout()
    assert _serve(io.BytesIO(request), stdout, io.StringIO()) == 1
    assert stdout.getvalue() == b"fi"
    with TarlAuditArchive(str(path), create=False) as archive:
        report = archive.stdout_report()
    assert report.valid
    assert [r.outcome for r in report.receipts] == ["uncertain"]


def test_legacy_archive_read_only_inspection_does_not_create_journal(tmp_path):
    path = tmp_path / "prior.sqlite3"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE prior_archive_marker (item INTEGER)")
    result = inspect(path)
    assert result["valid"] and result["receipts"] == []
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT name FROM sqlite_master").fetchall() == [
            ("prior_archive_marker",)
        ]


def test_canceling_prepared_dispatch_records_no_write(tmp_path):
    path = tmp_path / "canceled.sqlite3"
    digest = content_integrity(b"local fixture")
    launch_binding = LaunchBinding.new("reference", digest, entry=digest)
    runtime = TarlRuntime(PolicyParser.parse(POLICY), launch_binding=launch_binding)
    try:
        with TarlAuditArchive(str(path)) as archive:
            runtime.set_archive(archive).set_require_audit(True)
            proof = (
                CapabilityBroker(runtime, authority="operator")
                .require("write", "stdout")
                .proof
            )
            with StdoutDispatch() as dispatch:
                dispatch.prepare(runtime, proof)
                assert archive.stdout_report().receipts[0].outcome == "unresolved"
            report = archive.stdout_report()
            assert report.valid and report.receipts[0].outcome == "not_dispatched"
    finally:
        runtime.shutdown()


def test_reference_stdlib_writes_use_their_existing_policy_targets(tmp_path):
    guest = tmp_path / "native"
    entry = write(
        guest / "main.thirsty",
        "module stdlib_output: governed\n"
        'import "thirst::log" as log\n'
        'import "thirst::test" as tests\n'
        'log.info("info text")\n'
        'log.warn("warn text")\n'
        'log.error("error text")\n'
        'log.debug("debug text")\n'
        'tests.describe("suite name")\n'
        'tests.it("test name")\n',
    )
    policy = write(
        guest / "operator.tarl",
        'when action == "import" and target in ["thirst::log", "thirst::test"] => ALLOW\n'
        'when action == "write" and STARTS_WITH(target, "thirst::log.") => ALLOW\n'
        'when action == "write" and STARTS_WITH(target, "thirst::test.") => ALLOW\n'
        "when true => DENY\n",
    )
    archive = tmp_path / "native.sqlite3"
    run(
        (entry, policy),
        archive,
        "run",
        output="[INFO] info text\n[WARN] warn text\n[ERROR] error text\n[DEBUG] debug text\n"
        "\n  suite name\n    ✓ test name\n",
    )
    report = inspect(archive)
    assert report["valid"]
    assert len(report["receipts"]) == 6
    assert all(receipt["outcome"] == "flushed" for receipt in report["receipts"])


def test_native_assertion_propagates_terminal_stdout_error():
    def terminal():
        raise StdoutOutcomeUnavailable("terminal receipt failure")

    helper = STDLIB_MODULES["thirst::test"]()["assert_raises"]
    with pytest.raises(StdoutOutcomeUnavailable):
        helper(terminal)


def test_stdout_authorization_must_stay_live_after_intent_write(tmp_path):
    path = tmp_path / "expired.sqlite3"
    digest = content_integrity(b"timed fixture")
    binding = LaunchBinding.new("reference", digest, entry=digest)
    policy = PolicyParser.parse(
        'when action == "write" and target == "stdout" => ALLOW for: 2s'
    )
    clock = datetime(2026, 1, 1, tzinfo=UTC)
    runtime = TarlRuntime(policy, launch_binding=binding).set_clock(lambda: clock)
    try:
        with TarlAuditArchive(str(path)) as archive:
            runtime.set_archive(archive).set_require_audit(True)
            proof = (
                CapabilityBroker(runtime, authority="operator")
                .require("write", "stdout")
                .proof
            )
            with StdoutDispatch() as dispatch:
                dispatch.prepare(runtime, proof)
                dispatch.check_authorization_windows()
                clock += timedelta(seconds=2)
                with pytest.raises(StdoutIntentDenied, match="expired"):
                    dispatch.check_authorization_windows()
            report = archive.stdout_report()
            assert report.valid and report.receipts[0].outcome == "not_dispatched"
    finally:
        runtime.shutdown()

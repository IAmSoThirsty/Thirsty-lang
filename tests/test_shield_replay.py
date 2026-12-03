"""Durable admission at the boundary between a verified grant and stdout."""

import datetime as dt
import io
import multiprocessing
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.tarl.authority import AuthorityClaim, AuthorityIssuer, AuthorityVerifier
from utf.thirsty_lang import shield
from utf.thirsty_lang.shield import (
    ShieldDenied,
    ShieldRun,
    renew_shield_run,
    shield_audit_report,
    stdout_grant,
    stop_shield_run,
)

SOURCE = 'module status: governed\nshield {\n    pour "ready"\n}\n'
SITE = (2, 1)


@pytest.fixture
def credential():
    issuer = AuthorityIssuer("fixture", Ed25519PrivateKey.generate())
    grants = [stdout_grant(SOURCE, SITE, text) for text in ("ready", "other")]
    return (
        issuer.issue("worker", grants, ttl_seconds=600).to_dict(),
        issuer.public_key_bytes(),
    )


def new_run(credential, directory, sink, *, run_id=None, generation=None):
    encoded, key = credential
    claim = AuthorityClaim.from_dict(encoded)
    verifier = AuthorityVerifier().add_ed25519_key(claim.key_id, key)
    result = verifier.verify(claim)
    assert result.valid
    return ShieldRun(
        SOURCE,
        SITE,
        result.authority,
        sink,
        state_dir=directory,
        run_id=run_id,
        generation=generation,
    )


def crash_in_sink(credential, directory, run_id=None, generation=None):
    class CrashSink(io.BytesIO):
        def write(self, data):
            os._exit(37)

    with new_run(
        credential, directory, CrashSink(), run_id=run_id, generation=generation
    ) as run:
        run.dispatch("ready", lambda: True)


def test_process_exit_at_first_sink_access_does_not_restore_grant(credential, tmp_path):
    child = multiprocessing.get_context("spawn").Process(
        target=crash_in_sink, args=(credential, tmp_path)
    )
    child.start()
    try:
        child.join(45)
        assert child.exitcode == 37
    finally:
        if child.is_alive():
            child.terminate()
            child.join(10)
        child.close()
    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink) as restarted:
        with pytest.raises(ShieldDenied, match="already spent"):
            restarted.dispatch("ready", lambda: True)
        assert sink.getvalue() == b""
        restarted.dispatch("other", lambda: True)
        assert sink.getvalue() == b"other\n"


def test_checks_denials_and_surrender_leave_the_durable_use_available(
    credential, tmp_path
):
    directory = tmp_path / "state"
    sink = io.BytesIO()
    with new_run(credential, directory, sink) as first:
        first.check("ready", lambda: True)
        with pytest.raises(ShieldDenied, match="policy denied"):
            first.dispatch("ready", lambda: False)
        first.surrender()
        with pytest.raises(ShieldDenied, match="surrendered"):
            first.dispatch("ready", lambda: True)
    assert not directory.exists()
    with new_run(credential, directory, sink) as restarted:
        restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b"ready\n"


def test_default_ledger_follows_the_host_account_across_working_directories(
    credential, tmp_path, monkeypatch
):
    monkeypatch.delenv("THIRSTY_SHIELD_STATE_DIR", raising=False)
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(tmp_path))
    second = tmp_path / "other-working-directory"
    second.mkdir()
    monkeypatch.chdir(tmp_path)
    sink = io.BytesIO()
    with new_run(credential, None, sink) as first:
        first.dispatch("ready", lambda: True)
    assert (tmp_path / ".thirsty-lang/shield/stdout.sqlite3").is_file()
    monkeypatch.chdir(second)
    with new_run(credential, None, sink) as restarted:
        with pytest.raises(ShieldDenied, match="already spent"):
            restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b"ready\n"


def test_ledger_identity_uses_signed_content_and_trusted_issuer_key(
    credential, tmp_path
):
    encoded, key = credential
    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink) as first:
        first.dispatch("ready", lambda: True)
    algorithm, signature = encoded["signature"].split(":")
    copy = dict(encoded, signature=algorithm + ":" + signature.upper())
    with new_run((copy, key), tmp_path, sink) as replay:
        with pytest.raises(ShieldDenied, match="already spent"):
            replay.dispatch("ready", lambda: True)
    other = AuthorityIssuer(encoded["key_id"], Ed25519PrivateKey.generate())
    claim = other.issue(
        encoded["subject"],
        encoded["grants"],
        now=dt.datetime.fromisoformat(encoded["issued_at"]),
        ttl_seconds=600,
    )
    assert claim.signing_bytes() == AuthorityClaim.from_dict(encoded).signing_bytes()
    with new_run((claim.to_dict(), other.public_key_bytes()), tmp_path, sink) as fresh:
        fresh.dispatch("ready", lambda: True)
    assert sink.getvalue() == b"ready\nready\n"


def test_stop_during_reservation_rolls_back_the_provisional_spend(
    credential, tmp_path, monkeypatch
):
    reserved = threading.Event()
    resume = threading.Event()
    reserve = shield._reserve_grant

    @contextmanager
    def wait_before_handoff(directory, spend_id, run_id, generation, audit):
        with reserve(directory, spend_id, run_id, generation, audit) as fresh:
            reserved.set()
            assert resume.wait(20)
            yield fresh

    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink) as first, ThreadPoolExecutor(2) as pool:
        with monkeypatch.context() as patch:
            patch.setattr(shield, "_reserve_grant", wait_before_handoff)
            pending = pool.submit(first.dispatch, "ready", lambda: True)
            try:
                assert reserved.wait(10)
                pool.submit(first.stop).result(timeout=5)
            finally:
                resume.set()
            with pytest.raises(ShieldDenied, match="stopped"):
                pending.result(timeout=10)
    assert sink.getvalue() == b""
    with new_run(credential, tmp_path, sink) as restarted:
        restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b"ready\n"


def test_uncertain_commit_acknowledgement_never_reaches_sink(
    credential, tmp_path, monkeypatch
):
    reserve = shield._reserve_grant

    @contextmanager
    def lose_acknowledgement(directory, spend_id, run_id, generation, audit):
        with reserve(directory, spend_id, run_id, generation, audit) as fresh:
            yield fresh
        raise sqlite3.OperationalError("lost acknowledgement")

    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink) as first, monkeypatch.context() as patch:
        patch.setattr(shield, "_reserve_grant", lose_acknowledgement)
        with pytest.raises(ShieldDenied, match="ledger unavailable"):
            first.dispatch("ready", lambda: True)
        assert first.outcome == "unknown"
    with new_run(credential, tmp_path, sink) as restarted:
        with pytest.raises(ShieldDenied, match="already spent"):
            restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b""


def test_stop_upgrades_previous_ledger_without_losing_spends(credential, tmp_path):
    ledger = tmp_path / "stdout.sqlite3"
    with new_run(credential, tmp_path, io.BytesIO()) as run:
        run.dispatch("ready", lambda: True)
    with closing(sqlite3.connect(ledger)) as db, db:
        db.execute("DROP TABLE stopped_runs")
        db.execute("DROP TABLE run_generations")
        db.execute("DROP TABLE shield_admissions")
        db.execute("DROP TABLE shield_audit_gaps")
        db.execute("PRAGMA user_version = 0")
    stopped_id = uuid4().hex
    stop_shield_run(stopped_id, state_dir=tmp_path)
    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink, run_id=stopped_id) as stopped:
        with pytest.raises(ShieldDenied, match="stopped by operator"):
            stopped.dispatch("other", lambda: True)
    with new_run(credential, tmp_path, sink, run_id=uuid4().hex) as independent:
        with pytest.raises(ShieldDenied, match="already spent"):
            independent.dispatch("ready", lambda: True)
        independent.dispatch("other", lambda: True)
    assert sink.getvalue() == b"other\n"


def test_damaged_operator_state_does_not_reopen_a_stopped_run(credential, tmp_path):
    run_id = uuid4().hex
    stop_shield_run(run_id, state_dir=tmp_path)
    with closing(sqlite3.connect(tmp_path / "stdout.sqlite3")) as db, db:
        db.execute("DROP TABLE stopped_runs")
    with pytest.raises(ShieldDenied, match="operator stop unconfirmed"):
        stop_shield_run(run_id, state_dir=tmp_path)
    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink, run_id=run_id) as run:
        with pytest.raises(ShieldDenied, match="ledger unavailable"):
            run.dispatch("ready", lambda: True)
    assert sink.getvalue() == b""


def test_partial_write_is_still_spent_in_a_new_run(credential, tmp_path):
    class PartialSink(io.BytesIO):
        def write(self, record):
            return super().write(record[:2])

    sink = PartialSink()
    with new_run(credential, tmp_path, sink) as first:
        with pytest.raises(ShieldDenied, match="outcome unknown"):
            first.dispatch("ready", lambda: True)
    with new_run(credential, tmp_path, sink) as restarted:
        with pytest.raises(ShieldDenied, match="already spent"):
            restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b"re"


@pytest.mark.parametrize("damage", ["corrupt", "missing_table", "wrong_database"])
def test_broken_ledger_denies_output(credential, tmp_path, damage):
    ledger = tmp_path / "stdout.sqlite3"
    if damage == "missing_table":
        with new_run(credential, tmp_path, io.BytesIO()) as first:
            first.dispatch("ready", lambda: True)
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute("DROP TABLE spent_stdout")
    elif damage == "wrong_database":
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute("CREATE TABLE existing_data (id INTEGER PRIMARY KEY)")
    else:
        ledger.write_bytes(b"invalid SQLite file")
    sink = io.BytesIO()
    with new_run(credential, tmp_path, sink) as restarted:
        with pytest.raises(ShieldDenied, match="ledger"):
            restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b""


def test_generation_rotation_is_retryable_and_cannot_reactivate_retired_grants(
    tmp_path,
):
    run_id, first, second, third = (uuid4().hex for _ in range(4))
    renew_shield_run(run_id, first, state_dir=tmp_path)
    renew_shield_run(run_id, first, state_dir=tmp_path)
    renew_shield_run(run_id, second, previous=first, state_dir=tmp_path)
    renew_shield_run(run_id, second, previous=first, state_dir=tmp_path)
    with pytest.raises(ShieldDenied, match="does not match"):
        renew_shield_run(run_id, third, previous=first, state_dir=tmp_path)
    with pytest.raises(ShieldDenied, match="retired"):
        renew_shield_run(run_id, first, previous=second, state_dir=tmp_path)
    renew_shield_run(run_id, third, previous=second, state_dir=tmp_path)
    stop_shield_run(run_id, state_dir=tmp_path)
    with pytest.raises(ShieldDenied, match="stopped by operator"):
        renew_shield_run(run_id, uuid4().hex, previous=third, state_dir=tmp_path)


def test_competing_renewals_commit_one_successor(tmp_path):
    run_id, first = uuid4().hex, uuid4().hex
    choices = [uuid4().hex, uuid4().hex]
    renew_shield_run(run_id, first, state_dir=tmp_path)
    start = threading.Barrier(2)

    def renew(generation):
        start.wait(timeout=15)
        try:
            renew_shield_run(run_id, generation, previous=first, state_dir=tmp_path)
        except ShieldDenied as error:
            assert "does not match" in str(error)
            return None
        return generation

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(renew, choices))
    (winner,) = [value for value in results if value is not None]
    renew_shield_run(run_id, winner, previous=first, state_dir=tmp_path)


def test_generation_scope_cannot_publish_without_its_ledger(tmp_path):
    run_id, generation = uuid4().hex, uuid4().hex
    issuer = AuthorityIssuer("fixture", Ed25519PrivateKey.generate())
    scope = stdout_grant(SOURCE, SITE, "ready", run_id=run_id, generation=generation)
    signed = (
        issuer.issue("worker", [scope], ttl_seconds=600).to_dict(),
        issuer.public_key_bytes(),
    )
    correct = tmp_path / "active"
    renew_shield_run(run_id, generation, state_dir=correct)
    sink = io.BytesIO()

    with new_run(
        signed, tmp_path / "empty", sink, run_id=run_id, generation=generation
    ) as missing:
        with pytest.raises(ShieldDenied, match="generation is no longer active"):
            missing.dispatch("ready", lambda: True)
    assert sink.getvalue() == b""
    with new_run(signed, correct, sink, run_id=run_id, generation=generation) as active:
        active.dispatch("ready", lambda: True)
    assert sink.getvalue() == b"ready\n"


def test_upgrade_from_stop_ledger_keeps_stops_and_debits(credential, tmp_path):
    stopped_id = uuid4().hex
    stop_shield_run(stopped_id, state_dir=tmp_path)
    with new_run(credential, tmp_path, io.BytesIO()) as old:
        old.dispatch("ready", lambda: True)
    with closing(sqlite3.connect(tmp_path / "stdout.sqlite3")) as db, db:
        db.execute("DROP TABLE run_generations")
        db.execute("DROP TABLE shield_admissions")
        db.execute("DROP TABLE shield_audit_gaps")
        db.execute("PRAGMA user_version = 1")

    renew_shield_run(uuid4().hex, uuid4().hex, state_dir=tmp_path)
    with pytest.raises(ShieldDenied, match="stopped by operator"):
        renew_shield_run(stopped_id, uuid4().hex, state_dir=tmp_path)
    with new_run(credential, tmp_path, io.BytesIO()) as replay:
        with pytest.raises(ShieldDenied, match="already spent"):
            replay.dispatch("ready", lambda: True)


def test_generation_ledger_upgrade_preserves_history_and_stop(credential, tmp_path):
    run_id, first, current, stopped_id = (uuid4().hex for _ in range(4))
    renew_shield_run(run_id, first, state_dir=tmp_path)
    renew_shield_run(run_id, current, previous=first, state_dir=tmp_path)
    stop_shield_run(stopped_id, state_dir=tmp_path)
    with new_run(credential, tmp_path, io.BytesIO()) as run:
        run.dispatch("ready", lambda: True)
    with closing(sqlite3.connect(tmp_path / "stdout.sqlite3")) as db, db:
        db.execute("DROP TABLE shield_admissions")
        db.execute("DROP TABLE shield_audit_gaps")
        db.execute("ALTER TABLE run_generations DROP COLUMN audit_db")
        db.execute("PRAGMA user_version = 2")

    report = shield_audit_report(run_id, state_dir=tmp_path)
    assert report["active_generation"] == current
    assert report["audit_required"] is False
    assert shield_audit_report(stopped_id, state_dir=tmp_path)["stopped"] is True
    with pytest.raises(ShieldDenied, match="retired shield generation"):
        renew_shield_run(run_id, first, previous=current, state_dir=tmp_path)
    with new_run(credential, tmp_path, io.BytesIO()) as replay:
        with pytest.raises(ShieldDenied, match="already spent"):
            replay.dispatch("ready", lambda: True)


def test_audit_archive_must_be_independent_of_ledger(tmp_path):
    run_id, generation = uuid4().hex, uuid4().hex
    shield_audit_report(run_id, state_dir=tmp_path)
    ledger = tmp_path / "stdout.sqlite3"
    alias = tmp_path / "alias.db"
    os.link(ledger, alias)
    sidecar_archive = tmp_path / "with-aliased-sidecar.db"
    os.link(ledger, sidecar_archive.with_name(sidecar_archive.name + "-journal"))
    for archive in (
        ledger,
        tmp_path / "stdout.sqlite3-journal",
        alias,
        sidecar_archive,
    ):
        with pytest.raises(ShieldDenied, match="separate from the shield ledger"):
            renew_shield_run(run_id, generation, state_dir=tmp_path, audit_db=archive)
    stop_shield_run(run_id, state_dir=tmp_path)
    assert shield_audit_report(run_id, state_dir=tmp_path)["stopped"] is True


def test_archive_sidecar_alias_after_setup_leaves_operator_stop_available(tmp_path):
    run_id, generation = uuid4().hex, uuid4().hex
    archive = tmp_path / "archive.db"
    renew_shield_run(run_id, generation, state_dir=tmp_path, audit_db=archive)
    os.link(tmp_path / "stdout.sqlite3", tmp_path / "archive.db-journal")

    issuer = AuthorityIssuer("fixture", Ed25519PrivateKey.generate())
    grant = stdout_grant(SOURCE, SITE, "ready", run_id=run_id, generation=generation)
    credential = (
        issuer.issue("worker", [grant], ttl_seconds=600).to_dict(),
        issuer.public_key_bytes(),
    )
    sink = io.BytesIO()
    with new_run(
        credential, tmp_path, sink, run_id=run_id, generation=generation
    ) as run:
        with pytest.raises(ShieldDenied, match="required shield audit unavailable"):
            run.dispatch("ready", lambda: True)
    assert sink.getvalue() == b""
    assert not archive.exists()
    stop_shield_run(run_id, state_dir=tmp_path)
    report = shield_audit_report(run_id, state_dir=tmp_path)
    assert report["stopped"] is True
    assert report["last_audited_dispatch"] is None
    assert report["audit_gap"]["occurrences"] == 1


def test_crash_before_sink_confirmation_preserves_unknown_audited_outcome(tmp_path):
    run_id, generation = uuid4().hex, uuid4().hex
    renew_shield_run(
        run_id, generation, state_dir=tmp_path, audit_db=tmp_path / "audit.db"
    )
    issuer = AuthorityIssuer("fixture", Ed25519PrivateKey.generate())
    grant = stdout_grant(SOURCE, SITE, "ready", run_id=run_id, generation=generation)
    credential = (
        issuer.issue("worker", [grant], ttl_seconds=600).to_dict(),
        issuer.public_key_bytes(),
    )
    child = multiprocessing.get_context("spawn").Process(
        target=crash_in_sink, args=(credential, tmp_path, run_id, generation)
    )
    child.start()
    try:
        child.join(45)
        assert child.exitcode == 37
    finally:
        if child.is_alive():
            child.terminate()
            child.join(10)
        child.close()

    sink = io.BytesIO()
    with new_run(
        credential, tmp_path, sink, run_id=run_id, generation=generation
    ) as restarted:
        with pytest.raises(ShieldDenied, match="already spent"):
            restarted.dispatch("ready", lambda: True)
    assert sink.getvalue() == b""
    report = shield_audit_report(run_id, state_dir=tmp_path)
    assert report["last_audited_dispatch"]["outcome"] == "unknown"
    assert report["unconfirmed_dispatches"] == 1
    assert report["audit_gap"] is None
    with closing(sqlite3.connect(tmp_path / "audit.db")) as archive:
        rows = archive.execute(
            "SELECT intent_id FROM shield_dispatch_intents"
        ).fetchall()
    assert rows == [(report["last_audited_dispatch"]["intent_id"],)]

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


def new_run(credential, directory, sink, *, run_id=None):
    encoded, key = credential
    claim = AuthorityClaim.from_dict(encoded)
    verifier = AuthorityVerifier().add_ed25519_key(claim.key_id, key)
    result = verifier.verify(claim)
    assert result.valid
    return ShieldRun(
        SOURCE, SITE, result.authority, sink, state_dir=directory, run_id=run_id
    )


def crash_in_sink(credential, directory):
    class CrashSink(io.BytesIO):
        def write(self, data):
            os._exit(37)

    with new_run(credential, directory, CrashSink()) as run:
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
    def wait_before_handoff(directory, spend_id, run_id):
        with reserve(directory, spend_id, run_id) as fresh:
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
    def lose_acknowledgement(directory, spend_id, run_id):
        with reserve(directory, spend_id, run_id) as fresh:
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

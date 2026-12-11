"""Authenticated report intake enqueues facts for review without acting on peers."""

import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from uuid import uuid4

import pytest

from utf.tarl import keystore
from utf.tarl.authority import AuthorityIssuer, AuthorityVerifier
from utf.thirsty_lang import cli, shield, shield_reports
from utf.thirsty_lang.shield import (
    ShieldDenied,
    ShieldRun,
    acknowledge_shield_report,
    renew_shield_run,
    report_grant,
    shield_audit_report,
    shield_inbox,
    stdout_grant,
)
from utf.thirsty_lang.shield_reports import ReportSelectors

from .test_shield_hosts import ALLOW as ALLOW_STDOUT
from .test_shield_hosts import DENY, SITE, module, run_operator
from .test_shield_hosts import host_program_fixture as host_program_fixture

SELECTORS = ReportSelectors("reviewer", "worker-b", "resource-pressure", "ab" * 16)
ALLOW = (
    'when authority_authenticated == true and action == "report" '
    'and target == "shield-supervisor:reviewer" => ALLOW\nwhen true => DENY\n'
)


def source_for(selectors):
    literals = ", ".join(json.dumps(field) for field in selectors.to_dict().values())
    return module(f"report_peer({literals})")


SOURCE = source_for(SELECTORS)


@pytest.fixture
def issuer_key():
    return keystore.generate("report-test", keystore.ROLE_AUTHORITY_ISSUER)


def sign(key, subject, grant):
    issuer = AuthorityIssuer(key.key_id, key.private_bytes())
    return issuer.issue(subject, [grant], ttl_seconds=600)


def credential(key, subject, grant):
    claim = sign(key, subject, grant)
    verifier = AuthorityVerifier().add_ed25519_key(key.key_id, key.public_bytes())
    verified = verifier.verify(claim)
    assert verified.valid and verified.authority is not None
    return verified.authority


def managed(directory, audit=None):
    run_id, generation = uuid4().hex, uuid4().hex
    renew_shield_run(run_id, generation, state_dir=directory, audit_db=audit)
    return {"run_id": run_id, "generation": generation}


def make_run(directory, key, subject="observer", *, audit=None):
    ids = managed(directory, audit)
    authority = credential(key, subject, report_grant(SOURCE, SITE, SELECTORS, **ids))
    return (
        ShieldRun(
            SOURCE,
            SITE,
            authority,
            io.BytesIO(),
            state_dir=directory,
            report_supervisor="reviewer",
            **ids,
        ),
        ids,
    )


@pytest.mark.parametrize("first,second", [("run", "run-js"), ("run-js", "run")])
def test_installed_launchers_share_one_inbox_entry_and_leave_peer_live(
    tmp_path, issuer_key, host_program, first, second
):
    if shutil.which("node") is None:
        pytest.skip("Node is required for installed host comparison")
    directory = tmp_path / "state"
    ids = managed(directory, tmp_path / "audit.sqlite3")
    peer = module('pour "alive"')
    peer_ids = managed(directory)
    live = credential(
        issuer_key, "worker-b", stdout_grant(peer, SITE, "alive", **peer_ids)
    )
    source = tmp_path / "report.thirsty"
    source.write_text(SOURCE, encoding="utf-8")
    policy = tmp_path / "report.tarl"
    policy.write_text(ALLOW, encoding="utf-8")
    key_path = tmp_path / "issuer.pub.json"
    issuer_key.public_only().write(str(key_path))
    token = tmp_path / "observer.json"
    token.write_text(
        sign(
            issuer_key, "observer-a", report_grant(SOURCE, SITE, SELECTORS, **ids)
        ).to_json(),
        encoding="utf-8",
    )

    def launch(*arguments, status=0):
        proc = subprocess.run(
            [sys.executable, "-m", "utf.thirsty_lang.cli", *map(str, arguments)],
            cwd=tmp_path,
            env={**os.environ, "THIRSTY_SHIELD_STATE_DIR": str(directory)},
            capture_output=True,
            timeout=30,
        )
        assert proc.returncode == status, (proc.stdout, proc.stderr)
        return proc

    launch("build", source, "--policy", policy)
    flags = [
        "--policy",
        policy,
        "--authority-token",
        token,
        "--authority-key-file",
        key_path,
        "--shield-run-id",
        ids["run_id"],
        "--shield-generation",
        ids["generation"],
        "--shield-supervisor",
        "reviewer",
    ]
    entry = {"run": source, "run-js": source.with_suffix(".js")}
    assert launch(first, entry[first], *flags).stdout == b""
    assert launch(second, entry[second], *flags, status=2).stdout == b""

    reports = json.loads(launch("shield-inbox", "reviewer").stdout)
    (report,) = reports
    assert {
        field: report[field] for field in SELECTORS.to_dict()
    } == SELECTORS.to_dict()
    assert report["reporter"] == "observer-a"
    assert report["issuer"] == issuer_key.key_id
    summary = shield_audit_report(ids["run_id"], state_dir=directory)
    assert summary["last_audited_dispatch"]["intent_id"] == report["intent_id"]
    assert summary["last_audited_dispatch"]["outcome"] == "published"

    launch("shield-ack", "other", report["id"], status=2)
    launch("shield-ack", "reviewer", report["id"])
    launch("shield-ack", "reviewer", report["id"])
    assert json.loads(launch("shield-inbox", "reviewer").stdout) == []

    peer_status = shield_audit_report(peer_ids["run_id"], state_dir=directory)
    assert peer_status["active_generation"] == peer_ids["generation"]
    assert not peer_status["stopped"]
    peer_sink = io.BytesIO()
    with ShieldRun(peer, SITE, live, peer_sink, state_dir=directory, **peer_ids) as run:
        assert host_program("reference", peer, ALLOW_STDOUT)(run) == 0
    assert peer_sink.getvalue() == b"alive\n"

    manifest = json.loads(source.with_suffix(".manifest.json").read_text("utf-8"))
    assert manifest["build"]["shield"]["reports"] == [SELECTORS.to_dict()]
    assert manifest["required_capabilities"] == [
        {"action": "report", "target": SELECTORS.target, "source": "report_peer"}
    ]


@pytest.mark.parametrize("host", ["reference", "node"])
@pytest.mark.parametrize(
    "denial", ["policy", "supervisor", "grant", "stopped", "surrender"]
)
def test_denied_reports_do_not_queue(
    tmp_path, issuer_key, host_program, monkeypatch, host, denial
):
    directory = tmp_path / "state"
    ids = managed(directory)
    selectors = ReportSelectors("reviewer", "worker-b", "changed-code", "ab" * 16)
    source = (
        module("surrender()", SOURCE.splitlines()[2].strip())
        if denial == "surrender"
        else SOURCE
    )
    authority = credential(
        issuer_key,
        "observer",
        report_grant(
            source, SITE, selectors if denial == "grant" else SELECTORS, **ids
        ),
    )
    monkeypatch.setenv("THIRSTY_SHIELD_STATE_DIR", str(directory))
    if denial == "stopped":
        run_operator("shield-stop", ids["run_id"])
    with ShieldRun(
        source,
        SITE,
        authority,
        io.BytesIO(),
        state_dir=directory,
        report_supervisor="other" if denial == "supervisor" else "reviewer",
        **ids,
    ) as run:
        assert (
            host_program(host, source, DENY if denial == "policy" else ALLOW)(run) == 2
        )
        assert run.outcome == "unused"
    assert shield_inbox("reviewer", state_dir=directory) == []


@pytest.mark.parametrize(
    "expr",
    [
        'report_peer("reviewer", "worker-b", "resource-pressure", "../file")',
        'report_peer("reviewer", "worker-b", "contains spaces", "' + "ab" * 16 + '")',
        'report_peer("reviewer", "worker-b", "resource-pressure")',
        'report_peer("reviewer", "worker-b", "resource-pressure", 1)',
        'report_peer("reviewer", "worker-b", "resource-pressure", "' + "a" * 33 + '")',
        'drink item = report_peer("reviewer", "worker-b", "resource-pressure", "'
        + "ab" * 16
        + '")',
    ],
)
def test_shield_reports_require_fixed_bounded_metadata(expr):
    _, errors, _ = cli._check_source(module(expr))
    assert errors


def test_rate_limit_survives_acknowledgement_and_releases_at_window_end(
    tmp_path, issuer_key, monkeypatch
):
    now = [10_000]
    monkeypatch.setattr(shield_reports, "time", lambda: now[0])
    for _ in range(4):
        run, _ = make_run(tmp_path, issuer_key)
        with run:
            run.report(SELECTORS, lambda target: True)
        (item,) = shield_inbox("reviewer", state_dir=tmp_path)
        acknowledge_shield_report("reviewer", item["id"], state_dir=tmp_path)
    held, _ = make_run(tmp_path, issuer_key)
    with held:
        with pytest.raises(ShieldDenied, match="reporter rate limit"):
            held.report(SELECTORS, lambda target: True)
        assert held.outcome == "unused"
        now[0] += 60
        held.report(SELECTORS, lambda target: True)
    assert len(shield_inbox("reviewer", state_dir=tmp_path)) == 1


def test_inbox_keeps_fifo_order_and_reclaims_expired_capacity(
    tmp_path, issuer_key, monkeypatch
):
    monkeypatch.setattr(shield_reports, "_MAX_FOR_SUPERVISOR", 2)
    monkeypatch.setattr(shield_reports, "_MAX_ROWS", 2)
    now = [10_000]
    monkeypatch.setattr(shield_reports, "time", lambda: now[0])
    for reporter in ("first", "second"):
        run, _ = make_run(tmp_path, issuer_key, subject=reporter)
        with run:
            run.report(SELECTORS, lambda target: True)
    assert [
        r["reporter"] for r in shield_inbox("reviewer", state_dir=tmp_path, limit=2)
    ] == ["first", "second"]
    (first,) = shield_inbox("reviewer", state_dir=tmp_path, limit=1)
    acknowledge_shield_report("reviewer", first["id"], state_dir=tmp_path)
    run, _ = make_run(tmp_path, issuer_key, subject="third")
    with run:
        with pytest.raises(ShieldDenied, match="review inbox is full"):
            run.report(SELECTORS, lambda target: True)
        now[0] += 86_400
        assert shield_inbox("reviewer", state_dir=tmp_path, limit=2) == []
        run.report(SELECTORS, lambda target: True)
    (third,) = shield_inbox("reviewer", state_dir=tmp_path, limit=2)
    assert third["reporter"] == "third"


@pytest.mark.parametrize("capacity", ["_MAX_PENDING", "_MAX_FOR_SUPERVISOR"])
def test_concurrent_publishers_cannot_exceed_the_inbox_bound(
    tmp_path, issuer_key, monkeypatch, capacity
):
    monkeypatch.setattr(shield_reports, capacity, 1)
    runs = [
        make_run(tmp_path, issuer_key, subject=subject)[0] for subject in ("one", "two")
    ]
    simultaneous = threading.Barrier(2)

    def evaluate(target):
        simultaneous.wait(10)
        return True

    def dispatch(run):
        try:
            run.report(SELECTORS, evaluate)
        except ShieldDenied as exc:
            assert "review inbox is full" in str(exc)
            return False
        return True

    with runs[0], runs[1], ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(dispatch, runs))
        assert sorted(results) == [False, True]
        live = runs[results.index(False)]
        assert live.outcome == "unused"
        (item,) = shield_inbox("reviewer", state_dir=tmp_path, limit=1)
        acknowledge_shield_report("reviewer", item["id"], state_dir=tmp_path)
        live.report(SELECTORS, lambda target: True)
    (item,) = shield_inbox("reviewer", state_dir=tmp_path, limit=1)
    assert item["reporter"] in {"one", "two"}


def test_stop_while_policy_is_pending_prevents_atomic_enqueue(
    tmp_path, issuer_key, monkeypatch
):
    arrived, resume = threading.Event(), threading.Event()
    monkeypatch.setenv("THIRSTY_SHIELD_STATE_DIR", str(tmp_path))
    run, ids = make_run(tmp_path, issuer_key)

    def evaluate(target):
        assert target == SELECTORS.target
        arrived.set()
        assert resume.wait(10)
        return True

    with run, ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(run.report, SELECTORS, evaluate)
        try:
            assert arrived.wait(10)
            run_operator("shield-stop", ids["run_id"])
        finally:
            resume.set()
        with pytest.raises(ShieldDenied, match="stopped"):
            job.result(10)
    assert shield_inbox("reviewer", state_dir=tmp_path) == []


def test_unconfirmed_ledger_commit_rolls_back_report_and_debit(
    tmp_path, issuer_key, monkeypatch
):
    run, _ = make_run(tmp_path, issuer_key)
    reserve = shield._reserve_grant

    @contextmanager
    def fail_before_commit(*args, **kw):
        with reserve(*args, **kw) as admitted:
            yield admitted
            raise sqlite3.OperationalError("synthetic rollback")

    with run, monkeypatch.context() as local:
        local.setattr(shield, "_reserve_grant", fail_before_commit)
        with pytest.raises(ShieldDenied, match="report denied"):
            run.report(SELECTORS, lambda target: True)
        assert run.outcome == "unknown"
    assert shield_inbox("reviewer", state_dir=tmp_path) == []


def test_required_report_audit_is_committed_before_queue_use(tmp_path, issuer_key):
    archive = tmp_path / "audit.sqlite3"
    run, ids = make_run(tmp_path, issuer_key, audit=archive)
    archive.mkdir()
    with run:
        with pytest.raises(ShieldDenied, match="required shield audit unavailable"):
            run.report(SELECTORS, lambda target: True)
        assert run.outcome == "unused"
        assert shield_inbox("reviewer", state_dir=tmp_path) == []
        assert (
            shield_audit_report(ids["run_id"], state_dir=tmp_path)["audit_gap"][
                "occurrences"
            ]
            == 1
        )
        archive.rmdir()
        run.report(SELECTORS, lambda target: True)
    (row,) = shield_inbox("reviewer", state_dir=tmp_path)
    assert row["intent_id"]

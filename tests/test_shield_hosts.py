"""The same one-use stdout authority must survive both execution hosts."""

import datetime as dt
import io
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import FrozenInstanceError, replace
from functools import partial
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.authority import AuthorityIssuer, AuthorityVerifier
from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang import cli, js_host, shield_node
from utf.thirsty_lang.interpreter import GovernanceViolation, Interpreter
from utf.thirsty_lang.shield import (
    ShieldDenied,
    ShieldRun,
    shield_audit_report,
    stdout_grant,
)

SITE = (2, 1)
ALLOW = 'when authority_authenticated == true and action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'
DENY = "when true => DENY\n"


def module(*statements):
    return (
        "module status: governed\nshield {\n"
        + "".join(f"    {statement}\n" for statement in statements)
        + "}\n"
    )


READY = module('pour "ready"')
TWICE = module('pour "ready"', 'pour "ready"')
SURRENDER = module("surrender()", 'pour "ready"')


def signed(
    source=READY,
    site=SITE,
    text="ready",
    *,
    now=None,
    ttl=300,
    run_id=None,
    generation=None,
):
    issuer = AuthorityIssuer("local-issuer", Ed25519PrivateKey.generate())
    verifier = AuthorityVerifier().add_ed25519_key(
        issuer.key_id, issuer.public_key_bytes()
    )
    claim = issuer.issue(
        "status-worker",
        [stdout_grant(source, site, text, run_id=run_id, generation=generation)],
        ttl_seconds=ttl,
        now=now,
    )
    result = verifier.verify(claim, now=now)
    assert result.valid and result.authority is not None
    return result.authority, verifier


@pytest.fixture(autouse=True)
def isolated_shield_state(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "THIRSTY_SHIELD_STATE_DIR", str((tmp_path / "shield-state").resolve())
    )


@pytest.fixture(autouse=True)
def no_publication_outside_the_bound_sink(capfd):
    yield
    assert capfd.readouterr().out == ""


def test_cli_processes_share_one_spend_across_hosts_and_restarts(tmp_path, monkeypatch):
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for cross-host CLI verification")
    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "scripts"))
    from verify_installed_shield import verify_hosts

    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    verify_hosts(tmp_path, [sys.executable, "-m", "utf.thirsty_lang.cli"], env)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_cli_run_id_requires_a_shield(host, tmp_path, monkeypatch, capfd):
    source = tmp_path / "status.thirsty"
    source.write_text('module status: governed\npour "ready"\n', encoding="utf-8")
    policy = tmp_path / "stdout.tarl"
    policy.write_text(ALLOW, encoding="utf-8")
    path = source if host == "run" else source.with_suffix(".js")
    argv = ["thirsty", host, str(path), "--policy", str(policy)]
    monkeypatch.setattr(sys, "argv", [*argv, "--shield-run-id", uuid4().hex])
    with pytest.raises(SystemExit) as stopped:
        cli.main()

    assert stopped.value.code == 2
    output = capfd.readouterr()
    assert output.out == ""
    assert "--shield-run-id requires a shield module" in output.err


@pytest.mark.parametrize(
    ("fault", "diagnostic"),
    [
        ("start", "could not start the Node shield worker"),
        ("exit", "Node shield worker exited with status 17"),
        ("deadline", "Node shield worker exceeded its execution deadline"),
        ("frame", "invalid Node shield request header"),
    ],
)
def test_node_transport_failure_is_reported_without_worker_output(
    fault, diagnostic, tmp_path, monkeypatch, capfd
):
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for the shield transport")
    path = tmp_path / "status.thirsty"
    path.write_text(READY, encoding="utf-8")
    policy = tmp_path / "stdout.tarl"
    policy.write_text(ALLOW, encoding="utf-8")
    tree, source = cli._checked_build_source(path)
    artifact = path.with_suffix(".js")
    artifact.write_bytes(cli._compile_governed_js(tree, source, ALLOW).encode())

    bootstrap, separator, _ = shield_node._BOOTSTRAP.partition(
        "new (require('node:module').Module)"
    )
    assert separator
    if fault == "start":

        def fail_start(*args, **kwargs):
            raise OSError("fixture-only host error")

        monkeypatch.setattr(shield_node.subprocess, "Popen", fail_start)
    elif fault == "exit":
        monkeypatch.setattr(
            shield_node,
            "_BOOTSTRAP",
            bootstrap
            + "fs.writeSync(2, 'fixture-only worker stderr'); process.exit(17)",
        )
    elif fault == "deadline":

        class ExpiredTimer:
            def __init__(self, seconds, function):
                self.function = function

            def start(self):
                self.function()

            def cancel(self):
                pass

            def join(self):
                pass

        monkeypatch.setattr(shield_node, "Timer", ExpiredTimer)
    else:
        monkeypatch.setattr(
            shield_node,
            "_BOOTSTRAP",
            bootstrap + "fs.writeSync(1, Buffer.from([255, 0, 0]))",
        )

    monkeypatch.setattr(
        sys, "argv", ["thirsty", "run-js", str(artifact), "--policy", str(policy)]
    )
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1
    output = capfd.readouterr()
    assert output.out == ""
    assert output.err == f"Node shield transport error: {diagnostic}\n"
    authority, _ = signed()
    with ShieldRun(READY, SITE, authority, io.BytesIO()) as handle:
        assert js_host.run_shield(artifact, ALLOW, handle) == 1
        assert handle.outcome == "unused"
    assert capfd.readouterr() == ("", "")


@pytest.fixture(name="host_program")
def host_program_fixture(tmp_path):
    def program(host, source, policy=ALLOW):
        if host == "node":
            if shutil.which("node") is None:
                pytest.skip("Node.js is required for the installed shield protocol")
            path = tmp_path / "status.thirsty"
            path.write_text(source, encoding="utf-8")
            tree, checked = cli._checked_build_source(path)
            artifact = path.with_suffix(".js")
            artifact.write_bytes(
                cli._compile_governed_js(tree, checked, policy).encode()
            )

            def execute(handle):
                return js_host.run_shield(artifact, policy, handle)

        else:

            def execute(handle):
                runtime = TarlRuntime(PolicyParser.parse(policy))
                try:
                    with Interpreter() as machine:
                        machine.attach_tarl(runtime)
                        if handle.authority is not None:
                            machine.set_verified_authority(handle.authority)
                        machine.interpret_shield(source, handle)
                finally:
                    runtime.shutdown()
                return 0

        def status(handle):
            try:
                return execute(handle)
            except (ShieldDenied, GovernanceViolation):
                return 2

        return status

    return program


@pytest.fixture(params=["reference", "node"])
def prepare(request, host_program):
    return partial(host_program, request.param)


def run_operator(*arguments):
    source = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-m", "utf.thirsty_lang.cli", *arguments],
        env={**os.environ, "PYTHONPATH": str(source)},
        capture_output=True,
        timeout=20,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")


@pytest.mark.parametrize(
    ("first", "second"), [("reference", "node"), ("node", "reference")]
)
def test_fresh_host_roots_refuse_the_same_spent_credential(first, second, host_program):
    spend = host_program(first, READY)
    replay = host_program(second, READY)
    authority, _ = signed()
    first_sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, first_sink) as first_run:
        assert spend(first_run) == 0
    assert first_sink.getvalue() == b"ready\n"

    second_sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, second_sink) as second_run:
        assert replay(second_run) == 2
        assert second_run.outcome == "unused"
    assert second_sink.getvalue() == b""

    independent, _ = signed()
    with ShieldRun(READY, SITE, independent, second_sink) as independent_run:
        assert replay(independent_run) == 0
    assert second_sink.getvalue() == b"ready\n"


@pytest.mark.parametrize(
    ("source", "status", "expected", "outcome"),
    [
        (READY, 0, b"ready\n", "published"),
        (
            module("drink n: Int = 3", "drink doubled = n + n", 'pour "ready"'),
            0,
            b"ready\n",
            "published",
        ),
        (TWICE, 2, b"ready\n", "published"),
        (SURRENDER, 2, b"", "unused"),
        (module("surrender()"), 0, b"", "unused"),
    ],
    ids=[
        "publish-once",
        "local-int-calculation",
        "second-write-refused",
        "holder-surrenders",
        "surrender-only",
    ],
)
def test_publication_budget(prepare, source, status, expected, outcome):
    execute = prepare(source)
    authority, _ = signed(source)
    sink = io.BytesIO()
    with ShieldRun(source, SITE, authority, sink) as run:
        assert execute(run) == status
        assert run.outcome == outcome
        assert sink.getvalue() == expected


@pytest.mark.parametrize(
    "mismatch",
    [
        "missing",
        "source",
        "site",
        "text",
        "expired",
        "unbounded",
        "copied",
        "revoked",
        "policy",
    ],
)
def test_authority_and_policy_both_required(prepare, mismatch):
    # Even a final blank line changes the signed source.
    signed_source = READY + "\n" if mismatch == "source" else READY
    signed_site = (3, 1) if mismatch == "site" else SITE
    signed_text = "different" if mismatch == "text" else "ready"
    issued = (
        dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
        if mismatch == "expired"
        else None
    )
    authority, verifier = signed(
        signed_source,
        signed_site,
        signed_text,
        now=issued,
        ttl=None if mismatch == "unbounded" else 300,
    )
    if mismatch == "copied":
        authority = replace(authority)
    execute = prepare(READY, DENY if mismatch == "policy" else ALLOW)
    sink = io.BytesIO()
    with ShieldRun(
        READY,
        SITE,
        None if mismatch == "missing" else authority,
        sink,
        policy_refusal_limit=1,
    ) as run:
        if mismatch == "revoked":
            verifier.revoke_key("local-issuer")
        assert execute(run) == 2
        status = run.snapshot()
        assert status.outcome == "unused"
        assert status.policy_refusals == int(mismatch == "policy")
        assert status.stopped is (mismatch == "policy")
    assert sink.getvalue() == b""


def test_two_workers_share_one_record(prepare):
    execute = prepare(READY)
    authority, _ = signed()
    sink = io.BytesIO()
    start = threading.Barrier(2)

    def worker(child):
        start.wait(timeout=30)
        return execute(child)

    with ShieldRun(READY, SITE, authority, sink) as root:
        with root.derive() as first, root.derive() as second:
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(worker, child) for child in (first, second)]
                assert sorted(job.result(timeout=60) for job in jobs) == [0, 2]
        assert root.outcome == "published"
    assert sink.getvalue() == b"ready\n"


def test_surrender_leaves_sibling_eligible(prepare):
    execute = prepare(READY)
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink) as root:
        with root.derive() as first, root.derive() as sibling:
            with first.derive() as descendant:
                first.surrender()
                assert execute(first) == 2
                assert execute(descendant) == 2
            assert root.outcome == "unused"
            assert sink.getvalue() == b""
            assert execute(sibling) == 0
        assert root.outcome == "published"
    assert sink.getvalue() == b"ready\n"


@pytest.mark.parametrize(
    "cause", ["operator", "policy", "operator_process", "renew_process"]
)
def test_stop_after_authorization_before_handoff(prepare, monkeypatch, cause):
    execute = prepare(READY)
    run_id = uuid4().hex if cause in {"operator_process", "renew_process"} else None
    generation = uuid4().hex if cause == "renew_process" else None
    if generation is not None:
        run_operator("shield-renew", run_id, generation)
    authority, _ = signed(
        run_id=run_id if generation is not None else None, generation=generation
    )
    checked = threading.Event()
    release = threading.Event()
    dispatch = ShieldRun.dispatch

    def paused_dispatch(self, text, authorize):
        def checked_authorize():
            result = authorize()
            checked.set()
            assert release.wait(timeout=60)
            return result

        return dispatch(self, text, checked_authorize)

    monkeypatch.setattr(ShieldRun, "dispatch", paused_dispatch)
    sink = io.BytesIO()
    with (
        ShieldRun(
            READY,
            SITE,
            authority,
            sink,
            policy_refusal_limit=1,
            run_id=run_id,
            generation=generation,
        ) as run,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        pending = pool.submit(execute, run)
        try:
            assert checked.wait(
                timeout=30
            ), "worker never reached the authorized handoff"
            if cause == "operator_process":
                run_operator("shield-stop", run_id)
            elif cause == "renew_process":
                run_operator(
                    "shield-renew", run_id, uuid4().hex, "--previous", generation
                )
            elif cause == "operator":
                pool.submit(run.stop).result(timeout=10)
            else:
                with pytest.raises(ShieldDenied, match="policy denied"):
                    pool.submit(run.derive().check, "ready", lambda: False).result(
                        timeout=10
                    )
            status = run.snapshot()
            assert status.stopped == (cause in {"operator", "policy"})
            assert status.outcome == "unused"
            assert status.policy_refusals == int(cause == "policy")
        finally:
            release.set()
        assert pending.result(timeout=30) == 2
        assert sink.getvalue() == b""


def test_independent_stop_wins_while_required_audit_waits(
    prepare, monkeypatch, tmp_path
):
    run_id, generation = uuid4().hex, uuid4().hex
    run_operator(
        "shield-renew", run_id, generation, "--audit-db", str(tmp_path / "audit.db")
    )
    authority, _ = signed(run_id=run_id, generation=generation)
    execute = prepare(READY)
    entered, release = threading.Event(), threading.Event()
    store_intent = TarlAuditArchive.store_shield_intent

    def stalled_archive(self, *args):
        entered.set()
        assert release.wait(timeout=45)
        store_intent(self, *args)

    monkeypatch.setattr(TarlAuditArchive, "store_shield_intent", stalled_archive)
    sink = io.BytesIO()
    with (
        ShieldRun(
            READY, SITE, authority, sink, run_id=run_id, generation=generation
        ) as run,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        pending = pool.submit(execute, run)
        try:
            assert entered.wait(timeout=20), "worker never reached its required archive"
            run_operator("shield-stop", run_id)
            report = shield_audit_report(run_id)
            assert report["stopped"] is True
            assert report["last_audited_dispatch"] is None
        finally:
            release.set()
        assert pending.result(timeout=30) == 2
        assert run.outcome == "unused"

    assert sink.getvalue() == b""
    assert shield_audit_report(run_id)["last_audited_dispatch"] is None


def change_issuer(verifier, operation):
    if operation == "revoke":
        verifier.revoke_key("local-issuer")
    else:
        replacement = AuthorityIssuer("local-issuer", Ed25519PrivateKey.generate())
        verifier.add_ed25519_key(replacement.key_id, replacement.public_key_bytes())


@pytest.mark.parametrize(
    "operation", ["stop", "revoke", "rotate", "operator_process", "renew_process"]
)
def test_revocation_acknowledges_in_flight_write(prepare, operation):
    execute = prepare(READY)
    run_id = uuid4().hex if operation in {"operator_process", "renew_process"} else None
    generation = uuid4().hex if operation == "renew_process" else None
    if generation is not None:
        run_operator("shield-renew", run_id, generation)
    authority, verifier = signed(
        run_id=run_id if generation is not None else None, generation=generation
    )
    writing = threading.Event()
    release = threading.Event()

    class PausingSink(io.BytesIO):
        def write(self, record):
            written = super().write(record)
            writing.set()
            assert release.wait(timeout=60)
            return written

    sink = PausingSink()
    with (
        ShieldRun(
            READY, SITE, authority, sink, run_id=run_id, generation=generation
        ) as run,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        pending = pool.submit(execute, run)
        try:
            assert writing.wait(timeout=30), "trusted sink did not receive the record"
            if operation == "operator_process":
                run_operator("shield-stop", run_id)
            elif operation == "renew_process":
                run_operator(
                    "shield-renew", run_id, uuid4().hex, "--previous", generation
                )
            elif operation == "stop":
                pool.submit(run.stop).result(timeout=10)
            else:
                pool.submit(change_issuer, verifier, operation).result(timeout=10)
            assert run.outcome == "in_flight"
            assert sink.getvalue() == b"ready\n"
        finally:
            release.set()
        assert pending.result(timeout=30) == 0
        assert run.outcome == "published"
        assert execute(run) == 2
    assert sink.getvalue() == b"ready\n"


def test_stopping_one_root_preserves_an_independent_run(prepare):
    execute = prepare(READY)
    first_authority, _ = signed()
    second_authority, _ = signed()
    first, second = io.BytesIO(), io.BytesIO()
    with ShieldRun(READY, SITE, first_authority, first) as stopped:
        with ShieldRun(READY, SITE, second_authority, second) as independent:
            stopped.stop()
            assert execute(stopped) == 2
            assert execute(independent) == 0
    assert first.getvalue() == b""
    assert second.getvalue() == b"ready\n"


def test_partial_publication_cannot_be_retried(prepare):
    class PartialSink(io.BytesIO):
        def write(self, record):
            return super().write(record[:2])

    execute = prepare(READY)
    authority, _ = signed()
    sink = PartialSink()
    with ShieldRun(READY, SITE, authority, sink) as run:
        assert execute(run) == 2
        assert run.outcome == "unknown"
        assert sink.getvalue() == b"re"
        assert execute(run) == 2
        assert sink.getvalue() == b"re"
        assert run.snapshot().policy_refusals == 0


@pytest.mark.parametrize(
    "source",
    [
        module("drink count = 1", "pour count"),
        module('pour "rea" + "dy"'),
        module('import "thirst::json" as data'),
        module('glass callback() { pour "ready" }', "callback()"),
        module('shield { pour "ready" }'),
        READY + "drink outside = 1\n",
    ],
    ids=["dynamic", "nonliteral", "import", "callback", "nested", "mixed-module"],
)
def test_static_bound_rejects_unsupported_source(tmp_path, monkeypatch, capfd, source):
    path = tmp_path / "protected.thirsty"
    path.write_text(source, encoding="utf-8")
    policy = tmp_path / "policy.tarl"
    policy.write_text(ALLOW, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["thirsty", "build", str(path), "--target", "js", "--policy", str(policy)],
    )
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 1
    diagnostics = capfd.readouterr()
    assert diagnostics.out == ""
    assert "shield" in diagnostics.err.lower()
    assert set(tmp_path.iterdir()) == {path, policy}


@pytest.mark.parametrize("target", ["js", "wasm-pyodide", "llvm-ir"])
def test_shield_refuses_compatibility_builds_before_emission(
    tmp_path, monkeypatch, capfd, target
):
    path = tmp_path / "protected.thirsty"
    path.write_text(READY, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["thirsty", "build", str(path), "--target", target, "--allow-governance-loss"],
    )
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 1
    diagnostics = capfd.readouterr()
    assert diagnostics.out == ""
    assert "shield" in diagnostics.err.lower()
    assert set(tmp_path.iterdir()) == {path}


@pytest.mark.parametrize("operation", ["revoke", "rotate"])
def test_issuer_change_before_final_admission_refuses_stale_worker(
    prepare, monkeypatch, operation
):
    execute = prepare(READY)
    authority, verifier = signed()
    waiting = threading.Event()
    release = threading.Event()
    guard = AuthorityVerifier.admission_guard

    @contextmanager
    def at_admission(cls, subject):
        # The preliminary eligibility checks and TARL decision already passed.
        # Hold the worker at the verifier boundary before the slot transfers.
        waiting.set()
        assert release.wait(timeout=60)
        with guard(subject) as reason:
            yield reason

    monkeypatch.setattr(AuthorityVerifier, "admission_guard", classmethod(at_admission))
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink) as run, run.derive() as child:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(execute, child)
            try:
                assert waiting.wait(
                    timeout=30
                ), "worker did not reach the final issuer check"
                pool.submit(change_issuer, verifier, operation).result(timeout=10)
            finally:
                release.set()
            assert pending.result(timeout=30) == 2
        with child.derive() as descendant:
            assert execute(descendant) == 2
        assert run.outcome == "unused"
        assert sink.getvalue() == b""


def test_last_public_derivation_can_publish_once(prepare):
    execute = prepare(READY)
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink) as root:
        leaf = root
        for _ in range(64):
            leaf = leaf.derive()
        with pytest.raises(ShieldDenied):
            leaf.derive()
        assert execute(leaf) == 0
        assert execute(leaf) == 2
        assert root.outcome == "published"
        assert sink.getvalue() == b"ready\n"


def test_node_watchdog_cancels_only_its_pending_handoff(tmp_path, monkeypatch):
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for the shield protocol")
    path = tmp_path / "status.thirsty"
    path.write_text(READY, encoding="utf-8")
    tree, source = cli._checked_build_source(path)
    artifact = path.with_suffix(".js")
    artifact.write_bytes(cli._compile_governed_js(tree, source, ALLOW).encode())
    timers = Queue()
    checked = threading.Event()
    release = threading.Event()
    dispatch = ShieldRun.dispatch

    class ObservedTimer(threading.Timer):
        def start(self):
            super().start()
            timers.put(self)

    def paused_dispatch(self, text, authorize):
        def after_worker_liveness_check():
            decision = authorize()
            checked.set()
            assert release.wait(timeout=60)
            return decision

        return dispatch(self, text, after_worker_liveness_check)

    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink) as run:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
            patch.setattr(shield_node, "Timer", ObservedTimer)
            patch.setattr(ShieldRun, "dispatch", paused_dispatch)
            pending = pool.submit(js_host.run_shield, artifact, ALLOW, run)
            try:
                assert checked.wait(
                    timeout=30
                ), "worker never passed its liveness check"
                # Fire the installed watchdog callback now, without sleeping for its deadline.
                timer = timers.get(timeout=5)
                pool.submit(timer.function).result(timeout=10)
            finally:
                release.set()
            with pytest.raises(ShieldDenied):
                pending.result(timeout=30)
        assert sink.getvalue() == b""
        assert run.outcome == "unused"
        assert js_host.run_shield(artifact, ALLOW, run) == 0
        assert sink.getvalue() == b"ready\n"


def test_slot_transfer_is_inside_issuer_guard(prepare, monkeypatch):
    execute = prepare(READY)
    authority, verifier = signed()
    sink = io.BytesIO()
    guard = AuthorityVerifier.admission_guard
    held_during_transfer = []

    def issuer_key_lock_held():
        # Check from a different thread so a reentrant key lock cannot mask a mismatch.
        if verifier._keys_lock.acquire(blocking=False):
            verifier._keys_lock.release()
            return False
        return True

    with (
        ShieldRun(READY, SITE, authority, sink) as run,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):

        @contextmanager
        def observe(cls, subject):
            with guard(subject) as reason:
                # The public outcome accessor would reacquire this run's held state lock.
                before = run._shared.outcome
                yield reason
                if before == "unused" and run._shared.outcome == "in_flight":
                    held_during_transfer.append(
                        pool.submit(issuer_key_lock_held).result(timeout=5)
                    )

        monkeypatch.setattr(AuthorityVerifier, "admission_guard", classmethod(observe))
        assert execute(run) == 0
        assert held_during_transfer == [True]
        assert sink.getvalue() == b"ready\n"


@pytest.mark.parametrize("limit", [None, 2])
def test_policy_refusal_snapshot_across_hosts(prepare, limit):
    authority, _ = signed()
    sink = io.BytesIO()
    run = ShieldRun(READY, SITE, authority, sink, policy_refusal_limit=limit)
    prior = run.snapshot()
    deny = prepare(READY, DENY)
    assert deny(run.derive()) == 2
    assert run.snapshot().policy_refusals == 1
    assert deny(run.derive()) == 2
    status = run.derive().snapshot()
    assert status.stopped is (limit is not None)
    assert status.policy_refusals == 2
    assert status.policy_refusal_limit == limit
    assert status.outcome == "unused"
    assert prior.policy_refusals == 0
    with pytest.raises(FrozenInstanceError):
        prior.stopped = True
    assert sink.getvalue() == b""
    allow = prepare(READY)
    assert allow(run) == (0 if limit is None else 2)
    assert sink.getvalue() == (b"ready\n" if limit is None else b"")


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, 2**63])
def test_invalid_policy_refusal_limit(limit):
    with pytest.raises(ValueError, match="policy_refusal_limit"):
        ShieldRun(READY, SITE, None, io.BytesIO(), policy_refusal_limit=limit)


@pytest.mark.parametrize("first,second", [("reference", "node"), ("node", "reference")])
def test_mixed_hosts_share_only_their_run_cutoff(host_program, first, second):
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink, policy_refusal_limit=2) as run:
        assert host_program(first, READY, DENY)(run.derive()) == 2
        assert not run.snapshot().stopped
        assert host_program(second, READY, DENY)(run.derive()) == 2
        stopped = run.snapshot()
        assert stopped.stopped and stopped.policy_refusals == 2
        allow = host_program(first, READY)
        assert allow(run) == 2
        assert run.snapshot() == stopped and sink.getvalue() == b""
        with ShieldRun(
            READY, SITE, authority, sink, policy_refusal_limit=2
        ) as independent:
            assert allow(independent) == 0
            assert independent.snapshot().policy_refusals == 0
            assert sink.getvalue() == b"ready\n"


def test_late_node_policy_exception_cannot_stop_a_sibling(host_program, monkeypatch):
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink, policy_refusal_limit=1) as run:
        deny = host_program("node", READY, DENY)
        require = CapabilityBroker.require
        expired = threading.Event()

        def expire_during_refusal(broker, *args, **kwargs):
            try:
                return require(broker, *args, **kwargs)
            finally:
                expired.set()

        with monkeypatch.context() as patch:
            patch.setattr(CapabilityBroker, "require", expire_during_refusal)
            patch.setattr(
                shield_node, "monotonic", lambda: 60.0 if expired.is_set() else 0.0
            )
            assert deny(run.derive()) == 2
        assert expired.is_set()
        assert run.snapshot().policy_refusals == 0
        assert not run.snapshot().stopped
        assert host_program("node", READY)(run.derive()) == 0
        assert sink.getvalue() == b"ready\n"


def test_surrendered_callback_cannot_trip_sibling_cutoff():
    authority, _ = signed()
    run = ShieldRun(READY, SITE, authority, io.BytesIO(), policy_refusal_limit=1)
    child = run.derive()

    def surrender_and_fail():
        child.surrender()
        raise RuntimeError("policy evaluation interrupted")

    with pytest.raises(ShieldDenied, match="surrendered"):
        child.check("ready", surrender_and_fail)
    assert run.snapshot().policy_refusals == 0
    run.dispatch("ready", lambda: True)
    assert run.snapshot().outcome == "published"


@pytest.mark.parametrize("limit,expected", [(None, 2), (1, 1)])
def test_concurrent_policy_errors_count_only_until_cutoff(limit, expected):
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink, policy_refusal_limit=limit) as run:
        evaluating = threading.Barrier(2)

        def fail_policy():
            evaluating.wait(timeout=10)
            raise RuntimeError("policy evaluation interrupted")

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(run.derive().check, "ready", fail_policy) for _ in range(2)
            ]
            for job in jobs:
                with pytest.raises(ShieldDenied):
                    job.result(timeout=15)
        status = run.snapshot()
        assert status.policy_refusals == expected
        assert status.stopped is (limit is not None)
        assert status.outcome == "unused" and sink.getvalue() == b""


def test_passive_counter_saturates_without_closing_admission():
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink) as run:
        maximum = 2**63 - 1
        # Start just below the boundary instead of executing 2**63 callbacks.
        run._shared.policy_refusals = maximum - 1
        for _ in range(2):
            with pytest.raises(ShieldDenied, match="policy denied"):
                run.check("ready", lambda: False)
        assert run.snapshot().policy_refusals == maximum
        assert not run.snapshot().stopped
        run.dispatch("ready", lambda: True)
        assert sink.getvalue() == b"ready\n"


def test_embedded_node_shield_requires_matching_project_lock(
    tmp_path, monkeypatch, capfd
):
    from utf.thirsty_lang.package_manager import create_thirsty_lock

    if shutil.which("node") is None:
        pytest.skip("Node.js is required for the installed shield protocol")
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "status.thirsty"
    source.write_bytes(READY.encode("utf-8"))
    create_thirsty_lock(str(tmp_path))
    policy = tmp_path / "policy.tarl"
    policy.write_text(ALLOW, encoding="utf-8")
    args = ["thirsty", "build", str(source), "--policy", str(policy), "--locked"]
    monkeypatch.setattr(sys, "argv", args)
    cli.main()
    assert "Built:" in capfd.readouterr().out
    artifact = source.with_suffix(".js")
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(READY, SITE, authority, sink) as run:
        with pytest.raises(ValueError, match="lock selection"):
            js_host.run_shield(artifact, ALLOW, run)
        assert run.outcome == "unused"
        assert js_host.run_shield(artifact, ALLOW, run, locked=True) == 0
    assert sink.getvalue() == b"ready\n"

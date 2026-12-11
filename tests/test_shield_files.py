"""A shield reads one approved UTF-8 snapshot and releases through its own gate."""

import hashlib
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.tarl.authority import AuthorityIssuer, AuthorityVerifier
from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang import cli, shield_files
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.shield import (
    ShieldDenied,
    ShieldRun,
    file_read_grant,
    file_release_grant,
    renew_shield_run,
    shield_audit_report,
)
from utf.thirsty_lang.shield_files import ShieldFile

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch
from .test_shield_hosts import SITE, module, run_operator
from .test_shield_hosts import host_program_fixture as host_program_fixture

BIND = 'drink orders = sealed_file("orders")'
SOURCE = module(BIND, "drink copy = orders", 'release_to("report-worker", copy)')
REPORT_EXAMPLE = files("utf").joinpath("examples", "data_report")


def policy_for(spec, *, read=True, release=True):
    rules = []
    if read:
        rules.append(
            'when authority_authenticated == true and action == "read" '
            f"and target == {json.dumps(spec.read_target)} => ALLOW"
        )
    if release:
        rules.append(
            'when authority_authenticated == true and action == "release" '
            'and target == "shield-recipient:report-worker" => ALLOW'
        )
    return "\n".join([*rules, "when true => DENY", ""])


def configured_run(
    tmp_path, spec, *, source=SOURCE, audit=None, read=True, release=True
):
    state_dir = tmp_path / "state"
    run_id, generation = uuid4().hex, uuid4().hex
    renew_shield_run(run_id, generation, state_dir=state_dir, audit_db=audit)
    ids = {"run_id": run_id, "generation": generation}
    grants = []
    if read:
        grants.append(file_read_grant(source, SITE, "orders", spec, **ids))
    if release:
        grants.append(
            file_release_grant(source, SITE, "orders", "report-worker", spec, **ids)
        )
    issuer = AuthorityIssuer("file-fixture", Ed25519PrivateKey.generate())
    verifier = AuthorityVerifier().add_ed25519_key(
        issuer.key_id, issuer.public_key_bytes()
    )
    decision = verifier.verify(issuer.issue("reader", grants, ttl_seconds=600))
    assert decision.valid and decision.authority is not None
    return decision.authority, {
        "files": {"orders": spec},
        "state_dir": state_dir,
        **ids,
    }


def local_file(tmp_path, content, *, expected=None, limit=1048576):
    root = tmp_path / "files"
    root.mkdir(exist_ok=True)
    target = root / "orders.json"
    target.write_bytes(content)
    spec = ShieldFile(
        root,
        target.name,
        hashlib.sha256(content if expected is None else expected).hexdigest(),
        max_bytes=limit,
    )
    return spec, target


@pytest.mark.parametrize("first,second", [("reference", "node"), ("node", "reference")])
def test_released_snapshot_drives_unchanged_data_report_on_both_hosts(
    tmp_path, host_program, monkeypatch, first, second
):
    data = REPORT_EXAMPLE.joinpath("orders.json").read_bytes()
    spec, original = local_file(tmp_path, data)
    authority, options = configured_run(
        tmp_path, spec, audit=tmp_path / "audit.sqlite3"
    )
    recipient, stdout = io.BytesIO(), io.BytesIO()
    routes = {"report-worker": recipient}
    policy = policy_for(spec)
    with ShieldRun(
        SOURCE, SITE, authority, stdout, recipients=routes, **options
    ) as run:
        assert host_program(first, SOURCE, policy)(run) == 0
        assert run.snapshot().file_outcome == "captured"
        assert run.outcome == "published"

    def no_second_capture(spec):
        pytest.fail("a spent read grant reached the file adapter again")

    monkeypatch.setattr(shield_files, "capture", no_second_capture)
    with ShieldRun(
        SOURCE, SITE, authority, stdout, recipients=routes, **options
    ) as run:
        assert host_program(second, SOURCE, policy)(run) == 2
        assert run.snapshot().file_outcome == "unused"
    assert recipient.getvalue() == data
    assert stdout.getvalue() == b""
    assert original.read_bytes() == data

    summary = shield_audit_report(options["run_id"], state_dir=options["state_dir"])
    assert summary["last_audited_file_read"]["outcome"] == "captured"
    assert summary["last_audited_dispatch"]["outcome"] == "published"
    assert (
        summary["last_audited_file_read"]["intent_id"]
        != summary["last_audited_dispatch"]["intent_id"]
    )
    assert data not in (tmp_path / "audit.sqlite3").read_bytes()

    downstream = tmp_path / "consumer"
    downstream.mkdir()
    (downstream / "received.json").write_bytes(recipient.getvalue())
    monkeypatch.setenv("THIRSTY_REPORT_INPUT", "received.json")
    effects = [
        ("import", f"thirst::{name}") for name in ("collections", "json", "fs", "env")
    ]
    effects += [
        ("read", "thirst::env.get:THIRSTY_REPORT_INPUT"),
        ("read", "thirst::fs.read_file:received.json"),
        ("write", "stdout"),
    ]
    downstream_policy = (
        "".join(
            f"when action == {json.dumps(action)} and target == {json.dumps(target)} => ALLOW\n"
            for action, target in effects
        )
        + "when true => DENY\n"
    )
    entry, artifact, rules = compile_program(
        downstream,
        REPORT_EXAMPLE.joinpath("main.thirsty").read_text("utf-8"),
        downstream_policy,
    )
    for command, path in (("run", entry), ("run-js", artifact)):
        output = launch(
            downstream, command, path, "--policy", rules, "--authority", "report-worker"
        )
        assert json.loads(output.stdout) == {
            "orders": 4,
            "units": 8,
            "revenue_cents": 8900,
            "categories": [
                {"category": "books", "orders": 2, "units": 3, "revenue_cents": 4400},
                {
                    "category": "hardware",
                    "orders": 2,
                    "units": 5,
                    "revenue_cents": 4500,
                },
            ],
        }


@pytest.mark.parametrize("host", ["reference", "node"])
@pytest.mark.parametrize(
    "denial",
    ["read-policy", "read-grant", "wrong-path", "release-policy", "release-grant"],
)
def test_file_read_and_release_have_independent_grants(
    tmp_path, host_program, monkeypatch, host, denial
):
    spec, _ = local_file(tmp_path, b"private test data")
    authority, options = configured_run(
        tmp_path, spec, read=denial != "read-grant", release=denial != "release-grant"
    )
    read_denied = denial.startswith("read-") or denial == "wrong-path"
    if denial == "wrong-path":
        other = spec.root / "other.json"
        other.write_bytes(b"private test data")
        spec = ShieldFile(spec.root, other.name, spec.expected_sha256, nonce=spec.nonce)
        options["files"]["orders"] = spec
    if read_denied:

        def no_capture(spec):
            pytest.fail("an unauthorized read reached the file adapter")

        monkeypatch.setattr(shield_files, "capture", no_capture)
    recipient = io.BytesIO()
    policy = policy_for(
        spec, read=denial != "read-policy", release=denial != "release-policy"
    )
    with ShieldRun(
        SOURCE,
        SITE,
        authority,
        io.BytesIO(),
        recipients={"report-worker": recipient},
        **options,
    ) as run:
        assert host_program(host, SOURCE, policy)(run) == 2
        assert run.snapshot().file_outcome == ("unused" if read_denied else "captured")
        assert run.outcome == "unused"
    assert recipient.getvalue() == b""


@pytest.mark.parametrize("host", ["reference", "node"])
@pytest.mark.parametrize("fault", ["digest", "utf8", "limit", "link"])
def test_file_failure_withholds_release_and_leaves_read_spent(
    tmp_path, host_program, host, fault
):
    data = b"valid signed data"
    spec, path = local_file(
        tmp_path,
        b"\xff" if fault == "utf8" else data,
        expected=b"changed expected bytes" if fault == "digest" else None,
        limit=4 if fault == "limit" else 1024,
    )
    if fault == "link":
        alternate = tmp_path / "outside.json"
        alternate.write_bytes(data)
        path.unlink()
        try:
            path.symlink_to(alternate)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"Host did not permit a symlink fixture: {exc}")
    authority, options = configured_run(
        tmp_path, spec, audit=tmp_path / "audit.sqlite3"
    )
    recipient = io.BytesIO()
    execute = host_program(host, SOURCE, policy_for(spec))
    with ShieldRun(
        SOURCE,
        SITE,
        authority,
        io.BytesIO(),
        recipients={"report-worker": recipient},
        **options,
    ) as run:
        assert execute(run) == 2
        assert run.snapshot().file_outcome == "withheld"
        assert run.outcome == "unused"
    summary = shield_audit_report(options["run_id"], state_dir=options["state_dir"])
    assert summary["last_audited_file_read"]["outcome"] == "withheld"
    assert summary["last_audited_dispatch"] is None
    with ShieldRun(
        SOURCE,
        SITE,
        authority,
        io.BytesIO(),
        recipients={"report-worker": recipient},
        **options,
    ) as restarted:
        assert execute(restarted) == 2
        assert restarted.snapshot().file_outcome == "unused"
    assert recipient.getvalue() == b""


@pytest.mark.parametrize("host", ["reference", "node"])
@pytest.mark.parametrize("point", ["policy", "opened"])
def test_stop_precedes_capture_or_blocks_later_release(
    tmp_path, host_program, monkeypatch, host, point
):
    spec, _ = local_file(tmp_path, b"reviewed records")
    authority, options = configured_run(tmp_path, spec)
    monkeypatch.setenv("THIRSTY_SHIELD_STATE_DIR", str(options["state_dir"]))
    arrived, resume = threading.Event(), threading.Event()
    capture = shield_files.capture

    def adapter(config):
        assert point == "opened", "stopped approval reached file capture"
        data = capture(config)
        arrived.set()
        assert resume.wait(10)
        return data

    def hold_policy(original):
        def hold(self, action, target, *args, **kwargs):
            if action == "read":
                arrived.set()
                assert resume.wait(10)
            return original(self, action, target, *args, **kwargs)

        return hold

    monkeypatch.setattr(shield_files, "capture", adapter)
    if point == "policy":
        if host == "reference":
            monkeypatch.setattr(
                Interpreter,
                "_gate_capability",
                hold_policy(Interpreter._gate_capability),
            )
        else:
            monkeypatch.setattr(
                CapabilityBroker, "require", hold_policy(CapabilityBroker.require)
            )
    recipient = io.BytesIO()
    execute = host_program(host, SOURCE, policy_for(spec))
    with (
        ShieldRun(
            SOURCE,
            SITE,
            authority,
            io.BytesIO(),
            recipients={"report-worker": recipient},
            **options,
        ) as run,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        task = pool.submit(execute, run)
        try:
            assert arrived.wait(10)
            run_operator("shield-stop", options["run_id"])
        finally:
            resume.set()
        assert task.result(10) == 2
        assert run.snapshot().file_outcome == (
            "captured" if point == "opened" else "unused"
        )
        assert run.outcome == "unused"
    assert recipient.getvalue() == b""


def test_required_read_audit_refuses_before_opening(tmp_path, monkeypatch):
    spec, _ = local_file(tmp_path, b"approved bytes")
    archive = tmp_path / "audit.sqlite3"
    authority, options = configured_run(tmp_path, spec, audit=archive)

    def no_capture(config):
        pytest.fail("unconfirmed audit reached file capture")

    with ShieldRun(SOURCE, SITE, authority, io.BytesIO(), **options) as run:
        archive.mkdir()
        with monkeypatch.context() as temporary:
            temporary.setattr(shield_files, "capture", no_capture)
            with pytest.raises(ShieldDenied, match="required shield audit unavailable"):
                run.capture_file("orders", lambda target, path: True)
        assert run.snapshot().file_outcome == "unused"
        report = shield_audit_report(options["run_id"], state_dir=options["state_dir"])
        assert report["audit_gap"]["occurrences"] == 1
        assert report["last_audited_file_read"] is None
        archive.rmdir()
        run.capture_file("orders", lambda target, path: True)
        assert run.snapshot().file_outcome == "captured"


def test_reference_path_guard_constrains_the_shield_file_read(tmp_path, monkeypatch):
    spec, _ = local_file(tmp_path, b"reviewed records")
    authority, options = configured_run(tmp_path, spec)
    only_allowed = tmp_path / "other-root"
    only_allowed.mkdir()

    def no_capture(config):
        pytest.fail("a file outside the reference guard reached the adapter")

    monkeypatch.setattr(shield_files, "capture", no_capture)
    policy = TarlRuntime(PolicyParser.parse(policy_for(spec)))
    recipient = io.BytesIO()
    try:
        with (
            Interpreter() as machine,
            ShieldRun(
                SOURCE,
                SITE,
                authority,
                io.BytesIO(),
                recipients={"report-worker": recipient},
                **options,
            ) as run,
        ):
            machine.attach_tarl(policy)
            machine.set_verified_authority(authority)
            machine.set_path_guard([str(only_allowed)])
            with pytest.raises(ShieldDenied, match="file-read policy denied"):
                machine.interpret_shield(SOURCE, run)
            assert run.snapshot().file_outcome == "unused"
    finally:
        policy.shutdown()
    assert recipient.getvalue() == b""


def test_file_release_cannot_reopen_the_original_source(tmp_path):
    data = b"stable original"
    spec, original = local_file(tmp_path, data)
    authority, options = configured_run(tmp_path, spec)
    sink = io.BytesIO()
    with ShieldRun(
        SOURCE,
        SITE,
        authority,
        io.BytesIO(),
        recipients={"report-worker": sink},
        **options,
    ) as run:
        with pytest.raises(ShieldDenied, match="no verified capture"):
            run.release_file("orders", "report-worker", lambda target: True)
        run.capture_file("orders", lambda target, path: True)
        original.write_bytes(b"new file ignored")
        run.release_file("orders", "report-worker", lambda target: True)
    assert sink.getvalue() == data


@pytest.mark.parametrize(
    "source",
    [
        module('drink file = sealed_file("../orders.json")'),
        module(
            'drink file = sealed_file("orders")', 'drink next = sealed_file("other")'
        ),
        module(BIND, "pour orders"),
        module(BIND, "drink count = orders + 1"),
        module('drink file: Any = sealed_file("orders")'),
    ],
)
def test_sealed_files_reject_paths_and_data_flows(source):
    assert cli._check_source(source)[1]


@pytest.mark.parametrize(
    "name", ["../orders.json", "dir/../orders.json", "/orders.json", "C:orders.json"]
)
def test_host_descriptor_rejects_unconfined_names(tmp_path, name):
    with pytest.raises(ValueError, match="relative file path"):
        ShieldFile(tmp_path, name, "ab" * 32)


def test_manifest_discloses_symbolic_file_and_release_without_private_configuration(
    tmp_path,
):
    policy = "when true => ALLOW\n"
    entry = tmp_path / "sealed.thirsty"
    entry.write_text(SOURCE, encoding="utf-8")
    rules = tmp_path / "sealed.tarl"
    rules.write_text(policy, encoding="utf-8")
    launch(tmp_path, "build", entry, "--policy", rules)
    manifest = json.loads(entry.with_suffix(".manifest.json").read_text("utf-8"))
    assert manifest["build"]["shield"]["file_reads"] == ["orders"]
    assert manifest["build"]["shield"]["file_releases"] == [
        {"file": "orders", "recipient": "report-worker"}
    ]
    assert manifest["required_tarl_actions"] == ["read", "release"]

"""Opaque shield inputs can reach only the authorized recipient sink."""

import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.tarl.authority import AuthorityIssuer, AuthorityVerifier
from utf.tarl.broker import CapabilityBroker
from utf.thirsty_lang import cli
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.shield import (
    ShieldDenied,
    ShieldInput,
    ShieldRun,
    release_grant,
    release_target,
    renew_shield_run,
    shield_audit_report,
    stdout_grant,
)

from .test_shield_hosts import DENY, SITE, module, run_operator
from .test_shield_hosts import host_program_fixture as host_program_fixture

INPUT = 'drink report = sealed_input("status")'
SOURCE = module(INPUT, "drink alias = report", 'release_to("reviewer", alias)')
ALLOW = (
    'when authority_authenticated == true and action == "release" '
    'and target == "shield-recipient:reviewer" => ALLOW\nwhen true => DENY\n'
)
VALUE = "private synthetic report 42"


def issued(*grants):
    issuer = AuthorityIssuer("fixture", Ed25519PrivateKey.generate())
    verifier = AuthorityVerifier().add_ed25519_key(
        issuer.key_id, issuer.public_key_bytes()
    )
    decision = verifier.verify(issuer.issue("worker", grants, ttl_seconds=600))
    assert decision.valid and decision.authority is not None
    return decision.authority


def setup_run(tmp_path, *, source=SOURCE, audit_db=None, grant_recipient="reviewer"):
    directory = tmp_path / "state"
    run_id, generation = uuid4().hex, uuid4().hex
    renew_shield_run(run_id, generation, state_dir=directory, audit_db=audit_db)
    value = ShieldInput(VALUE)
    grant = release_grant(
        source,
        SITE,
        "status",
        grant_recipient,
        value,
        run_id=run_id,
        generation=generation,
    )
    options = {
        "state_dir": directory,
        "run_id": run_id,
        "generation": generation,
        "inputs": {"status": value},
    }
    return issued(grant), options


@pytest.mark.parametrize("first,second", [("reference", "node"), ("node", "reference")])
def test_release_reaches_exact_recipient_once_across_hosts(
    tmp_path, host_program, first, second
):
    audit = tmp_path / "audit.sqlite3"
    authority, options = setup_run(tmp_path, audit_db=audit)
    recipient, public, other = io.BytesIO(), io.BytesIO(), io.BytesIO()
    routes = {"reviewer": recipient, "other": other}

    with ShieldRun(
        SOURCE, SITE, authority, public, recipients=routes, **options
    ) as run:
        assert host_program(first, SOURCE, ALLOW)(run) == 0
        assert run.snapshot().outcome == "published"
    with ShieldRun(
        SOURCE, SITE, authority, public, recipients=routes, **options
    ) as restarted:
        assert host_program(second, SOURCE, ALLOW)(restarted) == 2
        assert restarted.snapshot().outcome == "unused"

    assert recipient.getvalue() == VALUE.encode() + b"\n"
    assert public.getvalue() == other.getvalue() == b""
    report = shield_audit_report(options["run_id"], state_dir=options["state_dir"])
    assert report["last_audited_dispatch"]["outcome"] == "published"
    assert report["unconfirmed_dispatches"] == 0
    assert VALUE.encode() not in audit.read_bytes()
    assert VALUE.encode() not in (options["state_dir"] / "stdout.sqlite3").read_bytes()
    assert VALUE not in repr(options["inputs"]["status"])
    assert VALUE not in json.dumps(report)


@pytest.mark.parametrize("host", ["reference", "node"])
@pytest.mark.parametrize(
    "denial", ["changed-value", "wrong-recipient", "policy", "no-route", "surrender"]
)
def test_release_denials_do_not_touch_any_sink(tmp_path, host_program, host, denial):
    source = (
        module(INPUT, "surrender()", 'release_to("reviewer", report)')
        if denial == "surrender"
        else SOURCE
    )
    authority, options = setup_run(
        tmp_path,
        source=source,
        grant_recipient="other" if denial == "wrong-recipient" else "reviewer",
    )
    if denial == "changed-value":
        original = options["inputs"]["status"]
        options["inputs"]["status"] = ShieldInput(
            VALUE[:-1] + "3", nonce=original.nonce
        )
    public, recipient, other = io.BytesIO(), io.BytesIO(), io.BytesIO()
    routes = {"other": other}
    if denial != "no-route":
        routes["reviewer"] = recipient
    policy = DENY if denial == "policy" else ALLOW
    with ShieldRun(
        source, SITE, authority, public, recipients=routes, **options
    ) as run:
        assert host_program(host, source, policy)(run) == 2
        assert run.outcome == "unused"
    assert public.getvalue() == recipient.getvalue() == other.getvalue() == b""


@pytest.mark.parametrize("host", ["reference", "node"])
def test_operator_stop_while_release_policy_is_pending(
    tmp_path, host_program, monkeypatch, host
):
    authority, options = setup_run(tmp_path)
    monkeypatch.setenv("THIRSTY_SHIELD_STATE_DIR", str(options["state_dir"]))
    arrived, resume = threading.Event(), threading.Event()

    def hold_policy(original):
        def hold(self, action, target, *args, **kwargs):
            if action == "release":
                assert target == release_target("reviewer")
                arrived.set()
                assert resume.wait(10)
            return original(self, action, target, *args, **kwargs)

        return hold

    if host == "node":
        monkeypatch.setattr(
            CapabilityBroker, "require", hold_policy(CapabilityBroker.require)
        )
    else:
        monkeypatch.setattr(
            Interpreter, "_gate_capability", hold_policy(Interpreter._gate_capability)
        )
    public, recipient = io.BytesIO(), io.BytesIO()
    execute = host_program(host, SOURCE, ALLOW)
    with (
        ShieldRun(
            SOURCE,
            SITE,
            authority,
            public,
            recipients={"reviewer": recipient},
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
        assert run.outcome == "unused"
    assert recipient.getvalue() == public.getvalue() == b""


@pytest.mark.parametrize(
    "attempt",
    [
        "pour report",
        "drink number = report + 1",
        'thirsty (report) { pour "true" }',
        'release_to("stdout", report)',
        'release_to("reviewer", "unbound")',
        "drink mut alias = report",
        "drink alias: Any = report",
        'release_to(recipient: "reviewer", input: report)',
    ],
)
def test_language_resolves_only_opaque_copies_and_fixed_recipient_releases(attempt):
    _, errors, _ = cli._check_source(module(INPUT, attempt))
    assert errors


def test_manifest_lists_selectors_and_release_policy_obligation(
    tmp_path, monkeypatch, capfd
):
    path = tmp_path / "report.thirsty"
    path.write_text(SOURCE, encoding="utf-8")
    policy = tmp_path / "release.tarl"
    policy.write_text(ALLOW, encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv", ["thirsty", "build", str(path), "--policy", str(policy)]
    )
    cli.main()
    manifest = json.loads(path.with_suffix(".manifest.json").read_text("utf-8"))
    assert manifest["build"]["shield"]["releases"] == [
        {"input": "status", "recipient": "reviewer"}
    ]
    assert manifest["required_capabilities"] == [
        {
            "action": "release",
            "target": release_target("reviewer"),
            "source": "release_to",
        }
    ]
    assert manifest["authority_requirements"]["authority_required"]
    artifact = path.with_suffix(".js").read_text("utf-8")
    assert VALUE not in artifact
    assert "sealed_input" not in artifact
    capfd.readouterr()


@pytest.mark.parametrize("host", ["reference", "node"])
def test_release_and_stdout_share_the_same_slot(tmp_path, host_program, host):
    source = module(INPUT, 'release_to("reviewer", report)', 'pour "public"')
    _, options = setup_run(tmp_path, source=source)
    ids = {name: options[name] for name in ("run_id", "generation")}
    authority = issued(
        release_grant(
            source, SITE, "status", "reviewer", options["inputs"]["status"], **ids
        ),
        stdout_grant(source, SITE, "public", **ids),
    )
    public, recipient = io.BytesIO(), io.BytesIO()
    execute = host_program(host, source, "when true => ALLOW\n")
    with ShieldRun(
        source, SITE, authority, public, recipients={"reviewer": recipient}, **options
    ) as run:
        assert execute(run) == 2
        assert run.outcome == "published"
    assert recipient.getvalue() == VALUE.encode() + b"\n"
    assert public.getvalue() == b""


@pytest.mark.parametrize("host", ["reference", "node"])
def test_required_audit_refusal_precedes_release_and_preserves_grant(
    tmp_path, host_program, host
):
    audit = tmp_path / "audit.sqlite3"
    authority, options = setup_run(tmp_path, audit_db=audit)
    audit.mkdir()
    public, recipient = io.BytesIO(), io.BytesIO()
    routes = {"reviewer": recipient}
    execute = host_program(host, SOURCE, ALLOW)
    with ShieldRun(
        SOURCE, SITE, authority, public, recipients=routes, **options
    ) as run:
        assert execute(run) == 2
        assert run.outcome == "unused"
    assert public.getvalue() == recipient.getvalue() == b""
    report = shield_audit_report(options["run_id"], state_dir=options["state_dir"])
    assert report["audit_gap"]["occurrences"] == 1
    audit.rmdir()
    with ShieldRun(
        SOURCE, SITE, authority, public, recipients=routes, **options
    ) as run:
        assert execute(run) == 0
    assert recipient.getvalue() == VALUE.encode() + b"\n"


def test_unknown_release_is_spent_and_recipient_failure_is_redacted(tmp_path):
    authority, options = setup_run(tmp_path, audit_db=tmp_path / "audit.sqlite3")

    class Partial(io.BytesIO):
        def write(self, data):
            super().write(data[:1])
            raise OSError(data.decode())

    public, partial = io.BytesIO(), Partial()
    with ShieldRun(
        SOURCE, SITE, authority, public, recipients={"reviewer": partial}, **options
    ) as run:
        with pytest.raises(ShieldDenied, match="publication outcome unknown") as error:
            run.release("status", "reviewer", lambda target: True)
        assert error.value.__suppress_context__
        assert VALUE not in str(error.value)
        assert run.outcome == "unknown"
    recipient = io.BytesIO()
    with ShieldRun(
        SOURCE, SITE, authority, public, recipients={"reviewer": recipient}, **options
    ) as restarted:
        with pytest.raises(ShieldDenied, match="already spent"):
            restarted.release("status", "reviewer", lambda target: True)
    assert partial.getvalue() == b"p"
    assert public.getvalue() == recipient.getvalue() == b""
    report = shield_audit_report(options["run_id"], state_dir=options["state_dir"])
    assert report["last_audited_dispatch"]["outcome"] == "unknown"
    assert report["unconfirmed_dispatches"] == 1

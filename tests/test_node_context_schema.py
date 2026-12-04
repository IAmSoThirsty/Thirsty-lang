"""Policy-bound Node builds enforce the same explicit TARL schema as reference."""

import io
import json
import shutil

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.schema import ContextSchema
from utf.thirsty_lang import js_host
from utf.thirsty_lang.shield import ShieldDenied, ShieldRun

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_shield_hosts import ALLOW, READY, SITE, signed

PROGRAM = """module reserve: governed
glass reserve(units: Int) -> Int effects [] requires units > 0
    ensures result == units {
    return units
}
pour reserve(12)
"""
DIRECT_RULES = (
    'when action == "reserve" and units <= 40 => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)
RULES = (
    'when action == "reserve" and VALUE_OR(units, 41) <= 40 => ALLOW\n'
    'when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW\n'
    "when true => DENY\n"
)
FIELDS = (
    {"name": "action", "kinds": ["string"]},
    {"name": "target", "kinds": ["string"], "required": False},
    {"name": "units", "kinds": ["int"], "required": False},
)
NODE = pytest.mark.skipif(shutil.which("node") is None, reason="Node is required")


def build(root, text=PROGRAM, rules=RULES, fields=FIELDS):
    source = write(root / "reserve.thirsty", text)
    policy = write(root / "reserve.tarl", rules)
    schema = write(root / "schema.json", json.dumps({"fields": fields}))
    launch(root, "build", source, "--policy", policy, "--context-schema", schema)
    return source, source.with_suffix(".js"), policy, schema


@NODE
def test_explicit_schema_binds_call_and_stdout_proofs_on_both_hosts(tmp_path):
    root = tmp_path / "guest"
    source, artifact, policy, schema = build(root)
    fingerprint = ContextSchema.from_dict({"fields": list(FIELDS)}).fingerprint()
    manifest = json.loads(source.with_suffix(".manifest.json").read_bytes())
    assert manifest["context_schema"]["status"] == "explicit"
    assert manifest["build"]["context_schema"] == {
        "mode": "explicit",
        "fingerprint": fingerprint,
    }
    recorded = []
    for host, target in (("run", source), ("run-js", artifact)):
        db = tmp_path / f"{host}.sqlite3"
        launch(
            root,
            host,
            target,
            "--policy",
            policy,
            "--context-schema",
            schema,
            "--authority",
            "operator",
            "--audit-db",
            db,
            "--require-audit",
            output="12\n",
        )
        with TarlAuditArchive(str(db), create=False) as archive:
            assert archive.verify_chain().valid
            proofs = archive.query(verdict="ALLOW")
            assert proofs
            assert all(
                proof.context_schema_hash == fingerprint
                and proof.context_schema_validation_status == "passed"
                and proof.launch_binding is not None
                and proof.launch_binding.host
                == ("node" if host == "run-js" else "reference")
                for proof in proofs
            )
        recorded.append(
            {(p.matched_condition, p.original_context_hash) for p in proofs}
        )
    assert len(recorded[0]) == 2
    assert {condition for condition, _ in recorded[0]} == {
        'action == "reserve" and VALUE_OR(units, 41) <= 40',
        'action == "write" and VALUE_OR(target, "") == "stdout"',
    }
    assert recorded[0] == recorded[1]


@NODE
def test_omitting_or_changing_bound_schema_cannot_start_guest(tmp_path):
    root = tmp_path / "guest"
    _, artifact, policy, _ = build(root)
    changed = write(
        root / "changed.json",
        json.dumps({"fields": [{**f, "required": True} for f in FIELDS]}),
    )
    equivalent = write(
        root / "equivalent.json",
        json.dumps({"fields": list(reversed(FIELDS))}, indent=2),
    )
    audit = tmp_path / "unused.sqlite3"
    command = (
        "run-js",
        artifact,
        "--policy",
        policy,
        "--authority",
        "operator",
        "--audit-db",
        audit,
        "--require-audit",
    )
    for flags in ((), ("--context-schema", changed)):
        launch(root, *command, *flags, code=1, output="", error="context schema")
        assert not audit.exists()
    launch(root, *command, "--context-schema", equivalent, output="12\n")


@NODE
def test_original_derived_schema_still_requires_fields(tmp_path):
    source = write(tmp_path / "reserve.thirsty", PROGRAM)
    policy = write(tmp_path / "reserve.tarl", DIRECT_RULES)
    launch(tmp_path, "build", source, "--policy", policy)
    manifest = json.loads(source.with_suffix(".manifest.json").read_bytes())
    assert manifest["context_schema"]["status"] == "complete"
    assert "context_schema" not in manifest["build"]
    for host, target in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            target,
            "--policy",
            policy,
            "--authority",
            "operator",
            code=2,
            output="",
            error="Governance denied",
        )


@NODE
def test_value_or_remains_optional_in_the_derived_schema(tmp_path, monkeypatch):
    source = write(tmp_path / "reserve.thirsty", PROGRAM)
    policy = write(tmp_path / "reserve.tarl", RULES)
    launch(tmp_path, "build", source, "--policy", policy)
    manifest = json.loads(source.with_suffix(".manifest.json").read_bytes())
    required = {
        field["name"]: field["required"]
        for field in manifest["context_schema"]["fields"]
    }
    assert required == {"action": True, "target": False, "units": False}
    monkeypatch.setenv("thirsty_js_context_schema_hash", "stale inherited pin")
    for host, target in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            target,
            "--policy",
            policy,
            "--authority",
            "operator",
            output="12\n",
        )


@NODE
def test_authored_schema_resolves_ambiguous_argument_kinds_and_enforces_them(tmp_path):
    rules = (
        'when action == "confirm" and actual == planned => ALLOW\n'
        "when true => DENY\n"
    )
    fields = [
        {"name": "action", "kinds": ["string"]},
        {"name": "actual", "kinds": ["int"]},
        {"name": "planned", "kinds": ["int"]},
    ]
    body = "glass confirm(actual: Any, planned: Any) requires true { return actual }\n"
    for name, value, expected in (("int", "12", 0), ("string", '"12"', 2)):
        root = tmp_path / name / "guest"
        text = body + f"confirm({value}, {value})\n"
        source = write(root / "reserve.thirsty", text)
        policy = write(root / "reserve.tarl", rules)
        launch(
            tmp_path,
            "build",
            source,
            "--policy",
            policy,
            code=1,
            error="derived context schema",
        )
        source, artifact, policy, schema = build(root, text, rules, fields)
        for host, target in (("run", source), ("run-js", artifact)):
            db = root.parent / f"{host}.sqlite3"
            launch(
                root,
                host,
                target,
                "--policy",
                policy,
                "--context-schema",
                schema,
                "--authority",
                "operator",
                "--audit-db",
                db,
                "--require-audit",
                code=expected,
                output="",
            )
            with TarlAuditArchive(str(db), create=False) as archive:
                (proof,) = archive.query(verdict="DENY" if expected else "ALLOW")
                assert proof.context_schema_validation_status == (
                    "failed" if expected else "passed"
                )


def test_invalid_schema_cannot_emit_an_artifact_or_start_a_broker(tmp_path):
    source = write(tmp_path / "program.thirsty", 'pour "unexpected"\n')
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    schema = write(tmp_path / "schema.json", '{"on_violation":"ALLOW","fields":[]}')
    launch(
        tmp_path,
        "build",
        source,
        "--policy",
        policy,
        "--context-schema",
        schema,
        code=1,
        error="cannot be ALLOW",
    )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()
    request = envelope("when true => ALLOW", "write")
    request["context_schema"] = {"on_violation": "ALLOW"}
    assert exchange(request)[:2] == (1, b"")


def test_inline_schema_requires_and_matches_the_verified_host_pin(monkeypatch):
    schema = ContextSchema.from_dict({"fields": list(FIELDS)})
    request = envelope("when true => ALLOW", "bind")
    provided = {**request, "context_schema": schema.to_dict()}
    monkeypatch.delenv("THIRSTY_JS_CONTEXT_SCHEMA_HASH", raising=False)
    assert exchange(provided)[:2] == (1, b"")

    monkeypatch.setenv("THIRSTY_JS_CONTEXT_SCHEMA_HASH", schema.fingerprint())
    assert exchange(provided) == (0, b"", "")
    assert exchange(request)[:2] == (1, b"")
    assert exchange({**request, "context_schema": {}})[:2] == (1, b"")
    assert exchange({**request, "context_schema": {"on_violation": "ALLOW"}})[:2] == (
        1,
        b"",
    )


@NODE
def test_shield_enforces_the_bound_schema_before_spending_the_grant(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("THIRSTY_SHIELD_STATE_DIR", str(tmp_path / "shield-state"))
    invalid_for_run = {
        "fields": [{"name": "authority_authenticated", "kinds": ["string"]}]
    }
    source, artifact, _, _ = build(tmp_path, READY, ALLOW, invalid_for_run["fields"])
    asserted = ContextSchema.from_dict(invalid_for_run)
    changed = ContextSchema.from_dict(
        {"fields": [{"name": "authority_authenticated", "kinds": ["bool"]}]}
    )
    authority, _ = signed()
    sink = io.BytesIO()
    with ShieldRun(source.read_text(encoding="utf-8"), SITE, authority, sink) as grant:
        with pytest.raises(ValueError, match="context schema"):
            js_host.run_shield(artifact, ALLOW, grant, context_schema=changed)
        with pytest.raises(ShieldDenied):
            js_host.run_shield(artifact, ALLOW, grant, context_schema=asserted)
        assert grant.outcome == "unused"
        assert sink.getvalue() == b""
        build(tmp_path, READY, ALLOW, changed.to_dict()["fields"])
        assert js_host.run_shield(artifact, ALLOW, grant, context_schema=changed) == 0
        assert sink.getvalue() == b"ready\n"

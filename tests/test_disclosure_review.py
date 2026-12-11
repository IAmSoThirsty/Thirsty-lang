"""Disclosure review uses the real TARL runtime and reproduces exact widenings."""

import io
import json
import subprocess
import sys
from dataclasses import asdict
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.tarl.authority import AuthorityIssuer, AuthorityVerifier
from utf.tarl.context import hash_context
from utf.tarl.disclosure import compare_disclosure, replay_disclosure
from utf.tarl.schema import ContextSchema, FieldSpec
from utf.thirsty_lang.shield import (
    ShieldInput,
    ShieldRun,
    release_grant,
    renew_shield_run,
)

from .test_shield_hosts import DENY, SITE, module
from .test_shield_hosts import host_program_fixture as host_program_fixture

REVIEWER = "shield-recipient:reviewer"
AUDITOR = "shield-recipient:auditor"


def rule(condition):
    return f"when {condition} => ALLOW\n{DENY}"


def release(target):
    return rule(
        f'IS_TRUE(authority_authenticated) and action == "release" and target == "{target}"'
    )


@pytest.mark.parametrize(
    ("action", "first", "second"),
    [
        ("release", REVIEWER, AUDITOR),
        ("report", "shield-supervisor:lead", "shield-supervisor:backup"),
    ],
)
def test_reports_widening_and_replays_exact_runtime_decisions(action, first, second):
    base = rule(
        f'authority_authenticated == true and action == "{action}" and target == "{first}"'
    )
    candidate = base.replace(
        f'target == "{first}"', f'target in ["{first}", "{second}"]'
    )
    result = compare_disclosure(base, candidate)
    assert result.status == "widened"
    witness = result.witness
    assert witness["context"]["target"] == second
    assert witness["context"]["action"] == action
    assert witness["context"]["authority_subject"] == witness["context"]["authority"]
    assert witness["baseline"]["verdict"] == "DENY"
    assert witness["candidate"]["verdict"] == "ALLOW"
    assert witness["context_hash"] == hash_context(witness["context"])
    decoded = json.loads(json.dumps(asdict(result)))
    replayed = replay_disclosure(base, candidate, decoded)
    assert replayed.status == "reproduced"
    assert replayed.witness == witness


@pytest.mark.parametrize("host", ["reference", "node"])
def test_witness_recipient_is_verified_in_real_disposable_shield(
    tmp_path, host_program, host
):
    base = release(REVIEWER)
    candidate = release(AUDITOR)
    result = compare_disclosure(base, candidate)
    assert result.status == "widened"
    config = result.witness["context"]
    source = module(
        'drink record = sealed_input("status")',
        'release_to("auditor", record)',
    )
    value = ShieldInput("synthetic fixture")
    run_id, generation = uuid4().hex, uuid4().hex
    state = tmp_path / "state"
    renew_shield_run(run_id, generation, state_dir=state)
    issuer = AuthorityIssuer("fixture", Ed25519PrivateKey.generate())
    verifier = AuthorityVerifier().add_ed25519_key(
        issuer.key_id, issuer.public_key_bytes()
    )
    credential = issuer.issue(
        config["authority_subject"],
        [
            release_grant(
                source,
                SITE,
                "status",
                "auditor",
                value,
                run_id=run_id,
                generation=generation,
            )
        ],
        ttl_seconds=600,
    )
    verified = verifier.verify(credential)
    assert verified.valid
    private, public = io.BytesIO(), io.BytesIO()
    arguments = {
        "state_dir": state,
        "run_id": run_id,
        "generation": generation,
        "inputs": {"status": value},
        "recipients": {"auditor": private},
    }
    with ShieldRun(source, SITE, verified.authority, public, **arguments) as run:
        assert host_program(host, source, base)(run) == 2
        assert private.getvalue() == b""
    with ShieldRun(source, SITE, verified.authority, public, **arguments) as run:
        assert host_program(host, source, candidate)(run) == 0
    assert private.getvalue() == b"synthetic fixture\n"
    assert public.getvalue() == b""


@pytest.mark.parametrize(
    "condition",
    [
        'action == "write" and target == "stdout"',
        'action == "release" and target == "shield-recipient:stdout"',
        'action == "release" and target == "shield-recipient:UPPER"',
        'action == "report" and target == "shield-recipient:reviewer"',
        'action == "release" and authority_authenticated == false',
        'action == "report" and authority == "' + "x" * 129 + '"',
        'action == "release" and "" in authority_grants',
    ],
)
def test_does_not_count_contexts_outside_the_authenticated_shield(condition):
    result = compare_disclosure(DENY, rule(condition))
    assert result.status == "no_widening"
    assert result.checked_contexts > 0


def test_equality_partitions_include_subject_matching_a_recipient():
    mismatch = rule('action == "release" and authority_subject != authority')
    schema = ContextSchema([FieldSpec("authority"), FieldSpec("authority_subject")])
    assert (
        compare_disclosure(DENY, mismatch, candidate_schema=schema).status
        == "no_widening"
    )

    result = compare_disclosure(
        DENY,
        rule('action == "release" and authority_subject == target'),
        candidate_schema=ContextSchema(
            [FieldSpec("authority_subject"), FieldSpec("target")]
        ),
    )
    assert result.status == "widened"
    assert (
        result.witness["context"]["authority_subject"]
        == result.witness["context"]["target"]
    )
    assert result.witness["context"]["target"].startswith("shield-recipient:")


def test_literal_grant_membership_is_enumerated_without_using_a_credential():
    base = rule(
        f'action == "release" and target == "{REVIEWER}" and "review-grant" in authority_grants'
    )
    candidate = rule(
        f'action == "release" and target == "{REVIEWER}" and '
        '("review-grant" in authority_grants or "second-grant" in authority_grants)'
    )
    result = compare_disclosure(base, candidate)
    assert result.status == "widened"
    assert result.witness["context"]["authority_grants"] == ["second-grant"]
    assert compare_disclosure(candidate, base).status == "no_widening"
    assert replay_disclosure(base, candidate, asdict(result)).status == "reproduced"


def test_first_match_and_escalation_have_real_policy_semantics():
    escalate = f'when action == "release" and target == "{AUDITOR}" => ESCALATE\n'
    assert (
        compare_disclosure(escalate + DENY, release(AUDITOR)).witness["baseline"][
            "verdict"
        ]
        == "ESCALATE"
    )
    shadowed = DENY + release(AUDITOR)
    assert compare_disclosure(DENY, shadowed).status == "no_widening"


def test_explicit_schema_change_is_bound_to_the_witness():
    policy = release(REVIEWER)
    old_schema = ContextSchema([FieldSpec("required_review_ticket")])
    new_schema = ContextSchema([])
    result = compare_disclosure(
        policy, policy, baseline_schema=old_schema, candidate_schema=new_schema
    )
    assert result.status == "widened"
    assert (
        result.policy_bindings["baseline"]["policy_sha256"]
        == result.policy_bindings["candidate"]["policy_sha256"]
    )
    assert (
        result.policy_bindings["baseline"]["schema_sha256"]
        != result.policy_bindings["candidate"]["schema_sha256"]
    )
    assert (
        replay_disclosure(
            policy,
            policy,
            asdict(result),
            baseline_schema=old_schema,
            candidate_schema=new_schema,
        ).status
        == "reproduced"
    )
    with pytest.raises(ValueError, match="schema identity"):
        replay_disclosure(policy, policy, asdict(result), baseline_schema=new_schema)


@pytest.mark.parametrize(
    "condition",
    [
        "quantity > 4",
        "LENGTH(authority_grants) == 2",
        'action == "release" and CURRENT_HOUR > 16',
    ],
)
def test_unsupported_rules_do_not_approve_a_policy(condition):
    result = compare_disclosure(DENY, rule(condition))
    assert result.status == "unverified"
    assert result.checked_contexts == 0


def test_context_budget_fails_closed():
    condition = " or ".join(f'"grant-{i}" in authority_grants' for i in range(13))
    result = compare_disclosure(DENY, rule(condition))
    assert result.status == "unverified"
    assert "context budget" in result.message


@pytest.mark.parametrize(
    "field", ["authority_subject", "authority_authenticated", "target", "context_hash"]
)
def test_replay_rejects_tampered_context_and_hash(field):
    candidate = release(REVIEWER)
    review = asdict(compare_disclosure(DENY, candidate))
    if field == "context_hash":
        review["witness"][field] = "sha256:" + "0" * 64
    else:
        review["witness"]["context"][field] = "changed-witness"
    with pytest.raises(ValueError, match="witness context"):
        replay_disclosure(DENY, candidate, review)


def test_cli_compare_replay_and_refuse_stale_policy(tmp_path):
    baseline, candidate, output = [
        tmp_path / part for part in ("old.tarl", "new.tarl", "review.json")
    ]
    baseline.write_text(DENY, encoding="utf-8")
    candidate.write_text(release(AUDITOR), encoding="utf-8")

    def invoke(*args, code=0):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "utf.tarl.cli",
                "disclosure",
                *map(str, args),
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert result.returncode == code, (result.stdout, result.stderr)
        return result

    result = invoke("compare", baseline, candidate, "--json", code=2)
    output.write_text(result.stdout, encoding="utf-8")
    assert (
        json.loads(invoke("replay", baseline, candidate, output, "--json").stdout)[
            "status"
        ]
        == "reproduced"
    )
    candidate.write_text(release(AUDITOR) + "# re-edited\n", encoding="utf-8")
    assert (
        "policy source or context schema identity"
        in invoke("replay", baseline, candidate, output, code=1).stderr
    )
    candidate.write_text(rule("quantity > 4"), encoding="utf-8")
    assert (
        json.loads(invoke("compare", baseline, candidate, "--json", code=3).stdout)[
            "status"
        ]
        == "unverified"
    )

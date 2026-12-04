"""Offline, replayable policy comparison for authenticated shield disclosures."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from itertools import product
from typing import Literal

from utf.tarl.context import canonical_context_bytes, hash_context
from utf.tarl.core import EOF, PolicyParser, SafeExpr
from utf.tarl.optional_analysis import (
    UnsupportedOptionalAnalysis,
    _check_policy_metadata,
    _condition_kind,
)
from utf.tarl.runtime import TarlRuntime
from utf.tarl.schema import ContextSchema
from utf.tarl.spec import TarlDecision, TarlPolicy, TarlVerdict
from utf.thirsty_lang.shield_reports import valid_report_identity, valid_selector_name

PROFILE = "tarl.shield-disclosure.v1"
MAX_POLICY_BYTES = 65_536
MAX_REVIEW_BYTES = 1_048_576
_MAX_RULES = 128
_MAX_CONTEXTS = 4096
_MAX_RULE_EVALUATIONS = 65_536
_PREFIXES = {"release": "shield-recipient:", "report": "shield-supervisor:"}
_FIELD_KINDS = {
    "action": "string",
    "target": "string",
    "authority": "string",
    "authority_subject": "string",
    "authority_authenticated": "bool",
}


@dataclass(frozen=True, slots=True)
class DisclosureReview:
    profile: str
    status: Literal["widened", "no_widening", "unverified", "reproduced"]
    policy_bindings: dict[str, dict[str, str]]
    checked_contexts: int
    message: str
    witness: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class _Policy:
    policy: TarlPolicy
    schema: ContextSchema
    source_hash: str


def _policy(text: str, schema: ContextSchema | None) -> _Policy:
    from utf.thirsty_lang.proof_obligations import derive_context_schema

    data = text.encode("utf-8")
    if len(data) > MAX_POLICY_BYTES:
        raise UnsupportedOptionalAnalysis(
            "policy source exceeds the disclosure review byte limit"
        )
    parsed = PolicyParser.parse(text)
    _check_policy_metadata(parsed)
    if schema is None:
        derived = derive_context_schema(text)
        if not derived.complete:
            raise UnsupportedOptionalAnalysis(
                "the derived context schema is incomplete"
            )
        schema = ContextSchema.from_dict(derived.to_dict())
    else:
        schema = ContextSchema.from_dict(schema.to_dict())
    return _Policy(parsed, schema, hashlib.sha256(data).hexdigest())


def _domain(base: _Policy, candidate: _Policy) -> tuple[set[str], set[str]]:
    rules = base.policy.rules + candidate.policy.rules
    if len(rules) > _MAX_RULES:
        raise UnsupportedOptionalAnalysis(
            "too many rules for bounded disclosure review"
        )
    literals = set(_PREFIXES)
    grants: set[str] = set()
    for rule in rules:
        parser = SafeExpr(PolicyParser._tokenize(rule.condition))
        expression = parser.parse_expr()
        if (
            parser.current().type != EOF
            or _condition_kind(
                expression, _FIELD_KINDS, literals, disclosure_grants=grants
            )
            != "bool"
        ):
            raise UnsupportedOptionalAnalysis(
                "disclosure review requires complete Boolean rules"
            )
    # A verified claim cannot contain an empty grant.
    grants.discard("")
    return literals, grants


def _fresh(prefix: str, excluded: set[str]) -> str:
    index = 0
    while f"{prefix}{index}" in excluded:
        index += 1
    return f"{prefix}{index}"


def _valid_target(action: str, target: str) -> bool:
    prefix = _PREFIXES.get(action)
    if prefix is None or not target.startswith(prefix):
        return False
    name = target[len(prefix) :]
    return valid_selector_name(name) and (action != "release" or name != "stdout")


def _context(
    action: str, target: str, subject: str, grants: list[str]
) -> dict[str, object]:
    return {
        "action": action,
        "target": target,
        "authority": subject,
        "authority_subject": subject,
        "authority_authenticated": True,
        "authority_grants": grants,
    }


def _cases(
    literals: set[str], grant_literals: set[str], rule_count: int
) -> Iterator[dict[str, object]]:
    limit = min(_MAX_CONTEXTS, _MAX_RULE_EVALUATIONS // max(1, rule_count))
    grant_cases = 1 << len(grant_literals)
    all_subjects = literals - {""}
    pairs: list[tuple[str, str, str]] = []
    for action, prefix in _PREFIXES.items():
        targets = sorted(value for value in literals if _valid_target(action, value))
        targets.append(_fresh(prefix + "comparison-recipient-", literals))
        for target in targets:
            # The two authority names alias one variable. That variable can also
            # equal the target or action, even if that string is absent from all rules.
            subjects = all_subjects | {target}
            if action == "report":
                subjects = {
                    subject for subject in subjects if valid_report_identity(subject)
                }
            other = _fresh("comparison-subject-", subjects | {target})
            for subject in [other, *sorted(subjects)]:
                pairs.append((action, target, subject))
                if len(pairs) * grant_cases > limit:
                    raise UnsupportedOptionalAnalysis(
                        "disclosure review exceeds its context budget"
                    )

    ordered_grants = sorted(grant_literals)
    placeholder = _fresh("offline-review-grant-", grant_literals)
    for action, target, subject in pairs:
        for mask in product((False, True), repeat=len(ordered_grants)):
            grants = [
                grant for grant, take in zip(ordered_grants, mask, strict=True) if take
            ]
            # Unmentioned real grants have the same predicate behavior. This
            # placeholder carries no authority and keeps the claim-shaped list nonempty.
            yield _context(action, target, subject, grants or [placeholder])


def _bindings(base: _Policy, candidate: _Policy) -> dict[str, dict[str, str]]:
    return {
        name: {
            "policy_sha256": item.source_hash,
            "schema_sha256": item.schema.fingerprint(),
        }
        for name, item in (("baseline", base), ("candidate", candidate))
    }


def _decision(decision: TarlDecision) -> dict[str, object]:
    return {
        "verdict": decision.verdict.value,
        "rule_index": decision.rule_index,
        "reason": decision.reason[:256],
    }


def _witness(
    context: dict[str, object], before: TarlDecision, after: TarlDecision
) -> dict[str, object]:
    return {
        "context": context,
        "context_hash": hash_context(context),
        "baseline": _decision(before),
        "candidate": _decision(after),
    }


def _runtime(stack: ExitStack, config: _Policy) -> TarlRuntime:
    runtime = TarlRuntime(config.policy)
    stack.callback(runtime.shutdown)
    runtime.set_context_schema(config.schema)
    return runtime


def compare_disclosure(
    baseline: str,
    candidate: str,
    *,
    baseline_schema: ContextSchema | None = None,
    candidate_schema: ContextSchema | None = None,
) -> DisclosureReview:
    """Check one runtime context per distinguishable authenticated disclosure case."""
    bindings: dict[str, dict[str, str]] = {}
    try:
        base = _policy(baseline, baseline_schema)
        changed = _policy(candidate, candidate_schema)
        bindings = _bindings(base, changed)
        literals, grants = _domain(base, changed)
        cases = _cases(
            literals, grants, len(base.policy.rules) + len(changed.policy.rules)
        )
        checked = 0
        with ExitStack() as stack:
            old_runtime, new_runtime = _runtime(stack, base), _runtime(stack, changed)
            for context in cases:
                checked += 1
                before, after = old_runtime.evaluate(context), new_runtime.evaluate(
                    context
                )
                if (
                    before.verdict != TarlVerdict.ALLOW
                    and after.verdict == TarlVerdict.ALLOW
                ):
                    return DisclosureReview(
                        PROFILE,
                        "widened",
                        bindings,
                        checked,
                        "Candidate allows an authenticated shield disclosure the baseline refuses",
                        _witness(context, before, after),
                    )
        return DisclosureReview(
            PROFILE,
            "no_widening",
            bindings,
            checked,
            "Candidate adds no ALLOW in the supported shield disclosure profile",
        )
    except (ValueError, RecursionError, SafeExpr.ParseError) as exc:
        return DisclosureReview(PROFILE, "unverified", bindings, 0, str(exc))


def replay_disclosure(
    baseline: str,
    candidate: str,
    review: object,
    *,
    baseline_schema: ContextSchema | None = None,
    candidate_schema: ContextSchema | None = None,
) -> DisclosureReview:
    """Re-evaluate the witness using the same policy and schema bindings."""
    if (
        type(review) is not dict
        or review.get("profile") != PROFILE
        or review.get("status") != "widened"
    ):
        raise ValueError("expected a widened shield disclosure review")
    base = _policy(baseline, baseline_schema)
    changed = _policy(candidate, candidate_schema)
    bindings = _bindings(base, changed)
    if review.get("policy_bindings") != bindings:
        raise ValueError(
            "policy source or context schema identity differs from the review"
        )
    _domain(base, changed)
    stored = review.get("witness")
    if type(stored) is not dict or type(stored.get("context")) is not dict:
        raise ValueError("missing shield disclosure witness context")
    raw = stored["context"]
    action, target, subject = raw.get("action"), raw.get("target"), raw.get("authority")
    grants = raw.get("authority_grants")
    if (
        type(action) is not str
        or type(target) is not str
        or not _valid_target(action, target)
        or type(subject) is not str
        or not subject
        or (action == "report" and not valid_report_identity(subject))
        or type(grants) is not list
        or not grants
        or any(type(grant) is not str or not grant for grant in grants)
        or len(set(grants)) != len(grants)
    ):
        raise ValueError("invalid shield disclosure witness context")
    context = _context(action, target, subject, grants)
    if canonical_context_bytes(raw) != canonical_context_bytes(context) or stored.get(
        "context_hash"
    ) != hash_context(context):
        raise ValueError("witness context or hash differs from the shield policy view")
    with ExitStack() as stack:
        before = _runtime(stack, base).evaluate(context)
        after = _runtime(stack, changed).evaluate(context)
    if before.verdict == TarlVerdict.ALLOW or after.verdict != TarlVerdict.ALLOW:
        raise ValueError("the witness does not reproduce a wider disclosure")
    observed = _witness(context, before, after)
    if canonical_context_bytes(stored) != canonical_context_bytes(observed):
        raise ValueError("witness decisions differ from the runtime observations")
    return DisclosureReview(
        PROFILE, "reproduced", bindings, 1, "Disclosure widening reproduced", observed
    )

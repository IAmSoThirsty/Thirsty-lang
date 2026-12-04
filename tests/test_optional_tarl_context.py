"""Optional Boolean checks preserve missing and malformed context boundaries."""

import json
import shutil
import sys

import pytest

from utf.tarl.analyzer import PolicyAnalyzer
from utf.tarl.context import ContextResolutionError
from utf.tarl.core import PolicyParser, SafeExpr
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlVerdict
from utf.thirsty_lang import cli
from utf.thirsty_lang.proof_obligations import derive_context_schema

from .test_js_source_modules import launch, write


@pytest.mark.parametrize(
    "expression, context, expected",
    [
        ("VALUE_OR(ticket.units, -1) == -1", {}, True),
        ("VALUE_OR(ticket.units, -1) == 0", {"ticket": {"units": 0}}, True),
        ('VALUE_OR(target, "") == ""', {}, True),
        ("VALUE_OR(ready, false)", {"ready": True}, True),
        ("VALUE_OR(ready, true)", {"ready": False}, False),
    ],
)
def test_value_or_uses_its_typed_default_only_for_a_missing_field(
    expression, context, expected
):
    assert SafeExpr.evaluate(expression, context) is expected


@pytest.mark.parametrize(
    "context",
    [
        {"ticket": 0},
        {"ticket": {"units": "2"}},
        {"ticket": {"units": True}},
        {"ticket": {"units": None}},
        {"ticket": {"units": 1}, "ticket.units": 2},
    ],
)
def test_value_or_keeps_bad_context_terminal_through_a_later_allow(context):
    policy = PolicyParser.parse(
        "when false and VALUE_OR(ticket.units, -1) == 0 => DENY\n"
        "when true => ALLOW\n"
    )
    runtime = TarlRuntime(policy)
    try:
        decision, proof = runtime.evaluate_with_proof(context)
    finally:
        runtime.shutdown()
    assert decision.verdict is TarlVerdict.DENY and proof.verdict is TarlVerdict.DENY


@pytest.mark.parametrize(
    "expression",
    [
        "VALUE_OR(CURRENT_DAY, 0) == 0",
        "VALUE_OR(ticket.units 0) == 0",
        "VALUE_OR(ticket.units, other) == 0",
        "VALUE_OR(ticket.units, 1 + 2) == 0",
        "VALUE_OR(ticket.units, 0, 1) == 0",
    ],
)
def test_value_or_requires_one_path_and_one_scalar_literal(expression):
    with pytest.raises(SafeExpr.ParseError):
        SafeExpr.evaluate(expression, {})


def test_value_or_does_not_make_direct_references_optional():
    derived = derive_context_schema(
        'when VALUE_OR(target, "") == "stdout" => ALLOW\n'
        "when VALUE_OR(amount, -1) > 0 => ALLOW\n"
        "when amount == 0 => DENY\n"
    )
    assert derived.complete
    assert derived.fields == [
        {"name": "amount", "kinds": ["number"], "required": True},
        {"name": "target", "kinds": ["string"], "required": False},
    ]


def test_optional_string_analysis_accounts_for_the_explicit_default():
    policy = PolicyParser.parse(
        'when VALUE_OR(target, "") == "stdout" => ALLOW\nwhen true => DENY\n'
    )
    result = PolicyAnalyzer(policy).check_coverage()
    assert result.available and result.passed


def test_is_true_infers_only_explicitly_optional_access():
    policy = (
        "when IS_TRUE(flags.ready) => ALLOW\n"
        "when ANY(items, item -> IS_TRUE(item.ready)) => ALLOW\n"
        "when true => DENY\n"
    )
    derived = derive_context_schema(policy)
    assert derived.complete
    assert derived.fields == [
        {"name": "flags.ready", "kinds": ["bool"], "required": False},
        {"name": "items", "kinds": ["list"], "required": True},
    ]

    required = derive_context_schema("when flags.ready => DENY\n" + policy)
    assert required.complete
    assert required.fields[0] == {
        "name": "flags.ready",
        "kinds": ["bool"],
        "required": True,
    }
    hidden_raw_use = derive_context_schema(
        "when (not flags.ready) in [true] => DENY\n" + policy
    )
    assert hidden_raw_use.complete
    assert hidden_raw_use.fields == required.fields

    conflict = derive_context_schema('when flags.ready == "yes" => DENY\n' + policy)
    assert not conflict.complete


@pytest.mark.parametrize(
    ("context", "verdict", "error"),
    [
        ({}, TarlVerdict.ALLOW, None),
        ({"flags": {}}, TarlVerdict.ALLOW, None),
        ({"flags": {"ready": False}}, TarlVerdict.ALLOW, None),
        ({"flags.ready": True}, TarlVerdict.DENY, None),
        ({"flags": {"ready": None}}, TarlVerdict.DENY, "context schema violation"),
        ({"flags": {"ready": "true"}}, TarlVerdict.DENY, "context schema violation"),
        ({"flags": 1}, TarlVerdict.DENY, "context schema violation"),
        (
            {"flags.ready": True, "flags": {"ready": False}},
            TarlVerdict.DENY,
            "conflict",
        ),
    ],
)
def test_is_true_does_not_fall_through_for_invalid_context(context, verdict, error):
    runtime = TarlRuntime(
        PolicyParser.parse("when IS_TRUE(flags.ready) => DENY\nwhen true => ALLOW\n")
    )
    try:
        assert runtime.ensure_context_schema()
        assert runtime.evaluate(context).verdict is verdict
        decision, proof = runtime.evaluate_with_proof(context)
        assert decision.verdict is verdict
        assert proof.verdict == verdict.value
        if error is not None:
            assert error in decision.reason.lower()
    finally:
        runtime.shutdown()


@pytest.mark.parametrize(
    "condition",
    [
        "IS_TRUE(flags.ready) in [true]",
        "(not IS_TRUE(flags.ready)) in [true]",
        "true in [IS_TRUE(flags.ready)]",
        "labels == [IS_TRUE(flags.ready)]",
    ],
)
def test_optional_schema_covers_predicates_in_nested_operands(condition):
    policy = f"when true => ALLOW\nwhen {condition} => DENY\n"
    derived = derive_context_schema(policy)
    assert derived.complete
    assert {
        "name": "flags.ready",
        "kinds": ["bool"],
        "required": False,
    } in derived.fields
    runtime = TarlRuntime(PolicyParser.parse(policy))
    try:
        assert runtime.ensure_context_schema()
        decision, _ = runtime.evaluate_with_proof(
            {"labels": [True], "flags": {"ready": "true"}}
        )
        assert decision.verdict is TarlVerdict.DENY
        assert "context schema violation" in decision.reason
    finally:
        runtime.shutdown()


@pytest.mark.parametrize(
    "condition",
    [
        "IS_TRUE()",
        "IS_TRUE(true)",
        "IS_TRUE(flag, other)",
        "IS_TRUE(flag == true)",
        "IS_TRUE(source:items)",
        "IS_TRUE(CURRENT_DAY)",
    ],
)
def test_is_true_rejects_nonpaths_and_extra_operands(condition):
    with pytest.raises(SafeExpr.ParseError):
        SafeExpr.evaluate(condition, {"flag": True})


@pytest.mark.parametrize("context", [{"flags": True}, {"flags": {"ready": 1}}])
def test_is_true_rejects_invalid_context_without_schema(context):
    with pytest.raises(ContextResolutionError):
        SafeExpr.evaluate("IS_TRUE(flags.ready)", context)


@pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="held file input hosts"
)
def test_guarded_policy_shares_read_import_and_stdout(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    write(tmp_path / "inputs" / "fixture.txt", "synthetic record")
    source = write(
        tmp_path / "report.thirsty",
        'module report: governed\nimport "thirst::fs" as fs\n'
        'pour fs.read_file("inputs/fixture.txt", 1024)\n',
    )
    policy = write(
        tmp_path / "report.tarl",
        'when action == "read" and IS_TRUE(within_root) => ALLOW\n'
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    args = ["thirsty", "run", str(source), "--policy", str(policy)]
    monkeypatch.setattr(sys, "argv", args + ["--path-guard-root", "inputs"])
    cli.main()
    assert capsys.readouterr().out == "synthetic record\n"

    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as denied:
        cli.main()
    assert denied.value.code == 2
    observed = capsys.readouterr()
    assert observed.out == ""
    assert "denied" in observed.err.lower()


def test_analyzer_finds_replayable_gap_shadow_and_conflict():
    gap_policy = PolicyParser.parse("when IS_TRUE(flags.ready) => ALLOW")
    coverage = PolicyAnalyzer(gap_policy).check_coverage()
    assert coverage.available and not coverage.passed
    assert coverage.gaps[0].example_context == {}
    assert "example: {}" in coverage.summary
    assert _governed_verdict(gap_policy, {}) == TarlVerdict.DENY

    policy = PolicyParser.parse(
        "when IS_TRUE(flags.ready) => ALLOW\n"
        "when IS_TRUE(flags.ready) => ESCALATE\n"
        "when true => DENY\n"
    )
    analyzer = PolicyAnalyzer(policy)
    assert analyzer.check_coverage().passed
    shadows = analyzer.check_shadows()
    assert shadows.available and not shadows.passed
    assert [(rule.rule_index, rule.shadowed_by) for rule in shadows.shadows] == [
        (1, [0])
    ]
    conflicts = analyzer.check_conflicts()
    assert conflicts.available and not conflicts.passed
    overlap = next(
        item for item in conflicts.conflicts if (item.rule_i, item.rule_j) == (0, 1)
    )
    assert overlap.example_context == {"flags": {"ready": True}}
    assert _governed_verdict(policy, overlap.example_context) == TarlVerdict.ALLOW


def _governed_verdict(policy, context):
    runtime = TarlRuntime(policy)
    try:
        assert runtime.ensure_context_schema()
        return runtime.evaluate(context).verdict
    finally:
        runtime.shutdown()


def test_analyzer_compares_optional_and_required_schemas_without_z3(monkeypatch):
    from utf.tarl import analyzer

    monkeypatch.setattr(analyzer, "_Z3_AVAILABLE", False)
    optional = PolicyParser.parse(
        "when IS_TRUE(flags.ready) => DENY\nwhen true => ALLOW\n", name="optional"
    )
    required = PolicyParser.parse(
        "when flags.ready == true => DENY\nwhen true => ALLOW\n", name="required"
    )
    assert PolicyAnalyzer.check_equiv(optional, optional).passed
    difference = PolicyAnalyzer.check_equiv(optional, required)
    assert difference.available and not difference.passed
    assert difference.counterexample == {}
    assert "counterexample: {}" in difference.summary
    assert _governed_verdict(optional, difference.counterexample) == TarlVerdict.ALLOW
    assert _governed_verdict(required, difference.counterexample) == TarlVerdict.DENY

    assert PolicyAnalyzer.check_refines(required, optional).passed
    violation = PolicyAnalyzer.check_refines(optional, required)
    assert violation.available and not violation.passed
    assert violation.counterexample == difference.counterexample


def test_analyzer_models_invalid_context_before_the_first_rule():
    guarded = PolicyParser.parse(
        "when true => ALLOW\nwhen IS_TRUE(flags.ready) => DENY"
    )
    unconditional = PolicyParser.parse("when true => ALLOW")
    result = PolicyAnalyzer.check_equiv(guarded, unconditional)
    assert result.available and not result.passed
    assert result.counterexample is not None
    assert _governed_verdict(guarded, result.counterexample) == TarlVerdict.DENY
    assert _governed_verdict(unconditional, result.counterexample) == TarlVerdict.ALLOW


def test_analyzer_combines_context_paths_that_are_scalar_and_object():
    nested = PolicyParser.parse("when IS_TRUE(flags.ready) => ALLOW")
    scalar = PolicyParser.parse("when IS_TRUE(flags) => ALLOW")
    result = PolicyAnalyzer.check_equiv(nested, scalar)
    assert result.available and not result.passed
    assert result.counterexample is not None
    assert _governed_verdict(nested, result.counterexample) != _governed_verdict(
        scalar, result.counterexample
    )


def test_analyzer_partitions_string_membership_and_boolean_expressions():
    membership = PolicyParser.parse(
        'when action in ["import", "write"] and IS_TRUE(flags.ready) in [true] => ALLOW'
    )
    disjunction = PolicyParser.parse(
        'when (action == "import" or action == "write") and IS_TRUE(flags.ready) => ALLOW'
    )
    identical = PolicyAnalyzer.check_equiv(membership, disjunction)
    assert identical.available and identical.passed

    differs = PolicyParser.parse(
        'when action not in ["import", "write"] and IS_TRUE(flags.ready) => ALLOW'
    )
    comparison = PolicyAnalyzer.check_equiv(membership, differs)
    assert comparison.available and not comparison.passed
    assert comparison.counterexample is not None
    assert _governed_verdict(
        membership, comparison.counterexample
    ) != _governed_verdict(differs, comparison.counterexample)


@pytest.mark.parametrize(
    "condition,reason",
    [
        ("IS_TRUE(flag) and amount > 3", "Boolean and string model"),
        ("IS_TRUE(flag) and CURRENT_HOUR == 12", "reserved identifier"),
        (" and ".join(f"IS_TRUE(flag{i})" for i in range(8)), "context budget"),
    ],
)
def test_analyzer_reports_unmodeled_optional_policies(condition, reason):
    policy = PolicyParser.parse(f"when {condition} => ALLOW")
    analyzer = PolicyAnalyzer(policy)
    results = (
        analyzer.check_coverage(),
        analyzer.check_shadows(),
        analyzer.check_conflicts(),
        analyzer.check_equiv(policy, policy),
        analyzer.check_refines(policy, policy),
    )
    for result in results:
        assert not result.available and not result.passed
        assert reason in result.message
        assert result.counterexample is None


def test_analyzer_requires_schema_source_to_match_the_rules():
    policy = PolicyParser.parse("when IS_TRUE(flag) => ALLOW")
    policy.rules[0].condition = "true"
    result = PolicyAnalyzer(policy).check_coverage()
    assert not result.available and not result.passed
    assert "rules differ from the schema source" in result.message


def test_analyzer_reports_time_bound_optional_rules():
    policy = PolicyParser.parse("when IS_TRUE(flag) => ALLOW for: 20s")
    result = PolicyAnalyzer(policy).check_coverage()
    assert not result.available and not result.passed
    assert "time-bound" in result.message


def test_node_policy_uses_the_same_optional_boolean_predicate(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for the portable policy check")
    policy = write(
        tmp_path / "stdout.tarl",
        "when IS_TRUE(authority_authenticated) => DENY\n"
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    source = write(
        tmp_path / "status.thirsty", 'module status: governed\npour "status"\n'
    )
    launch(tmp_path, "build", source, "--target", "js", "--policy", policy)
    launch(
        tmp_path,
        "run-js",
        source.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "observer",
        output="status\n",
    )
    build = json.loads(source.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    assert build["build"]["artifact_governance_required"] is True


def test_cli_reports_a_missing_context_as_the_equivalence_counterexample(
    tmp_path, monkeypatch, capsys
):
    import json
    import sys

    from utf.tarl.cli import main

    optional = tmp_path / "optional.tarl"
    optional.write_text(
        "when IS_TRUE(flag) => DENY\nwhen true => ALLOW\n", encoding="utf-8"
    )
    required = tmp_path / "required.tarl"
    required.write_text(
        "when flag == true => DENY\nwhen true => ALLOW\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["tarl", "analyze", "equiv", str(optional), str(required), "--json"],
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    result = json.loads(capsys.readouterr().out)
    assert result["available"] and not result["passed"]
    assert result["counterexample"] == {}


def test_lsp_diagnoses_supported_optional_rules_without_z3(monkeypatch):
    from utf.tarl import analyzer
    from utf.tarl.lsp import TarlLanguageServer

    monkeypatch.setattr(analyzer, "_Z3_AVAILABLE", False)
    server = TarlLanguageServer()
    supported = (
        "policy guarded:\n"
        "  when IS_TRUE(flags.ready) => ALLOW\n"
        "  when IS_TRUE(flags.ready) => DENY\n"
    )
    diagnostics = server.validate(supported)
    assert len(diagnostics) == 2
    assert diagnostics[0]["range"]["start"]["line"] == 2
    assert diagnostics[0]["message"].startswith("Dead rule:")
    assert "coverage" in diagnostics[1]["message"].lower()
    assert server.validate("when IS_TRUE(flag) and amount > 3 => ALLOW") == []

    impossible = server.validate("when flags == true and IS_TRUE(flags.ready) => ALLOW")
    assert any(
        "No context satisfies the derived schema" in diag["message"]
        for diag in impossible
    )

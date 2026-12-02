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


def test_optional_predicates_are_explicitly_unsupported_by_symbolic_analysis():
    policy = PolicyParser.parse("when IS_TRUE(flag) => ALLOW\nwhen true => DENY\n")
    analyzer = PolicyAnalyzer(policy)
    for result in (
        analyzer.check_coverage(),
        analyzer.check_shadows(),
        analyzer.check_conflicts(),
        analyzer.check_equiv(policy, policy),
        analyzer.check_refines(policy, policy),
    ):
        assert not result.available
        assert "does not model IS_TRUE" in result.message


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

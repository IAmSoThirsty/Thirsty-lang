"""Declared effect bounds survive higher-order calls and both execution hosts."""

import json
import shutil

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.typesys import (
    FunctionType,
    FunctionUnionType,
    is_assignable,
    unify,
)

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write


def test_effect_syntax_formats_and_retains_distinct_callable_bounds():
    source = (
        'glass effects() -> Int effects [write "stdout", import "thirst::time"] { return 3 }\n'
        "glass enclosed() effects [] requires true { return 4 }\n"
    )
    program, errors, _ = cli._check_source(source)
    assert not errors
    formatted = format_program(program)
    reparsed, errors, _ = cli._check_source(formatted)
    assert not errors
    assert [stmt.effects for stmt in reparsed.stmts] == [
        (("write", "stdout"), ("import", "thirst::time")),
        (),
    ]
    narrow = FunctionType(effects=frozenset())
    writer = FunctionType(effects=frozenset({("write", "stdout")}))
    unknown = FunctionType()
    assert is_assignable(narrow, writer)
    assert is_assignable(writer, unknown)
    assert not is_assignable(writer, narrow)
    assert not is_assignable(unknown, writer)
    assert isinstance(unify(narrow, writer), FunctionUnionType)


@pytest.mark.parametrize(
    "clause",
    [
        'effect [write "stdout"]',
        'effects [erase "stdout"]',
        'effects [write ""]',
        'effects [write "stdout", write "stdout"]',
        "effects [write stdout]",
        'effects [write "stdout"',
    ],
)
def test_malformed_effect_clause_is_a_parse_error(clause):
    program, errors, _ = cli._check_source(f"glass f() {clause} {{ return 1 }}\n")
    assert errors and program.parse_failed


@pytest.mark.parametrize(
    ("body", "target"),
    [
        ('pour "blocked"', "write stdout"),
        ('import "thirst::time" as t', "import thirst::time"),
        ('drink mut text: String = ""\nsip text', "read stdin"),
    ],
)
def test_static_visible_effects_cannot_exceed_bound(body, target):
    _, errors, _ = cli._check_source(f"glass f() effects [] {{\n{body}\n}}\n")
    assert any(
        target in error.message and "declared bound" in error.message
        for error in errors
    )


def test_broker_checks_effect_bound_before_policy_or_publication(monkeypatch):
    consulted = []

    def admission(*args, **kwargs):
        consulted.append((args, kwargs))
        raise AssertionError("Out-of-bound operation reached policy evaluation")

    monkeypatch.setattr(
        "utf.thirsty_lang.js_policy.CapabilityBroker.require", admission
    )
    request = dict(envelope("when true => ALLOW", "write"), effects=[])
    code, payload, message = exchange(request)
    assert code == 2 and payload == b"" and "declared bound" in message
    assert not consulted
    for malformed in (None, {}, [["write", "stdout"], ["write", "stdout"]]):
        assert exchange({**request, "effects": malformed})[:2] == (1, b"")


def compile_program(root, text, rules="when true => ALLOW\n"):
    if shutil.which("node") is None:
        pytest.skip("Node is required for effect bound verification")
    source = write(root / "program.thirsty", text)
    policy = write(root / "program.tarl", rules)
    launch(root, "build", source, "--policy", policy)
    return source, source.with_suffix(".js"), policy


def run_both(root, source, artifact, policy, **expected):
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            root,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            **expected,
        )


def test_allowed_effect_still_requires_policy(tmp_path):
    text = (
        'glass publish() effects [write "stdout"] { pour "allowed" }\n'
        'glass forward(cb) effects [write "stdout"] { cb() }\n'
        "forward(publish)\n"
    )
    source, artifact, policy = compile_program(tmp_path, text)
    run_both(tmp_path, source, artifact, policy, output="allowed\n")
    manifest = json.loads(
        source.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    declared = {
        function["name"]: function["effect_bound"] for function in manifest["functions"]
    }
    assert declared == {
        "publish": [{"action": "write", "target": "stdout"}],
        "forward": [{"action": "write", "target": "stdout"}],
    }
    policy.write_text("when true => DENY\n", encoding="utf-8")
    launch(tmp_path, "build", source, "--policy", policy)
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="governance denied"
    )


@pytest.mark.parametrize(
    ("body", "call"),
    [
        (
            'glass outside() effects [write "stdout"] { pour "blocked" }\n'
            "glass restrict(cb) effects [] { cb() }\n",
            "restrict(outside)",
        ),
        (
            'glass unrestricted() { pour "blocked" }\n'
            "glass restrict(cb) effects [] { cb() }\n"
            'glass wider(cb) effects [write "stdout"] { restrict(cb) }\n',
            "wider(unrestricted)",
        ),
    ],
)
def test_caller_and_definer_bounds_apply_through_dynamic_calls(tmp_path, body, call):
    text = body + (
        f'cleanup {{ spillage {{ {call} }} error {{ pour "handler" }} }}'
        ' finally { pour "finalizer" }\n'
    )
    source, artifact, policy = compile_program(tmp_path, text)
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="declared bound"
    )


def test_recursive_scope_restores_parent_then_unrestricted_scope(tmp_path):
    text = (
        "glass descend(n: Int) -> Int effects [] {\n"
        "    thirsty (n > 0) { return descend(n - 1) }\n"
        "    return 0\n}\n"
        'glass publish() effects [write "stdout"] {\n'
        "    descend(3)\n"
        '    pour "in caller"\n}\n'
        'publish()\npour "after return"\n'
    )
    source, artifact, policy = compile_program(tmp_path, text)
    run_both(tmp_path, source, artifact, policy, output="in caller\nafter return\n")


def test_local_module_effect_bound_and_exact_file_target(tmp_path):
    # The function's bound follows its exported value into the entry module.
    writer = write(
        tmp_path / "writer.thirsty",
        'import "thirst::fs" as fs\n'
        'glass save(path: String) effects [write "thirst::fs.write_file_atomic:allowed.txt"] {\n'
        '    fs.write_file_atomic(path, "went through")\n}\n',
    )
    text = (
        'import "writer.thirsty" as writer\n'
        "drink aliased = writer.save\n"
        'aliased("allowed.txt")\n'
        'aliased("denied.txt")\n'
    )
    source, artifact, policy = compile_program(tmp_path, text)
    assert writer.is_file()
    denied = write(tmp_path / "denied.txt", "previous")
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="governance denied"
    )
    assert (tmp_path / "allowed.txt").read_bytes() == b"went through"
    assert denied.read_bytes() == b"previous"
    assert not list(tmp_path.glob(".thirsty-stage-*"))


def test_empty_bound_allows_computation_without_reimporting_json(tmp_path):
    text = (
        'import "thirst::json" as json\n'
        "glass render(value) effects [] { return json.stringify(value) }\n"
        "pour render([1, 2])\n"
    )
    source, artifact, policy = compile_program(tmp_path, text)
    run_both(tmp_path, source, artifact, policy, output="[1, 2]\n")


def test_reference_escaped_closure_retains_defining_bound(tmp_path):
    source = write(
        tmp_path / "program.thirsty",
        'glass outside() { pour "blocked" }\n'
        "glass make() effects [] {\n"
        "    glass created() { outside() }\n"
        "    return created\n}\n"
        "drink escaped = make()\nescaped()\n",
    )
    policy = write(tmp_path / "program.tarl", "when true => ALLOW\n")
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "tester",
        code=2,
        output="",
        error="declared bound",
    )


def test_reference_predicates_cannot_widen_declared_effect_bound(tmp_path):
    source = write(
        tmp_path / "program.thirsty",
        'glass outside() -> Bool { pour "blocked"; return true }\n'
        "glass bounded() effects [] requires outside() { return 1 }\n"
        "bounded()\n",
    )
    policy = write(tmp_path / "program.tarl", "when true => ALLOW\n")
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "tester",
        code=2,
        output="",
        error="declared bound",
    )


@pytest.mark.parametrize("backend", ["js", "llvm-ir"])
def test_unenforced_build_modes_cannot_discard_effect_clause(tmp_path, backend):
    source = write(
        tmp_path / "program.thirsty",
        "glass f() -> Int effects [] { return 1 }\ndrink main = f()\n",
    )
    launch(
        tmp_path,
        "build",
        source,
        "--target",
        backend,
        "--allow-governance-loss",
        code=1,
        output="",
        error="effect",
    )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".ll").exists()

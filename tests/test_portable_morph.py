"""Portable morph declarations keep lexical scope and checked calls."""

import json

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write


def test_morph_defaults_capture_live_bindings_and_support_recursion(tmp_path):
    program = """glass make(seed: Int) {
    drink mut base = seed
    morph total(value: Int, adjust: Int = base, factor: Int = value) {
        (value + adjust) * factor
    }
    base = base + 1
    return total
}
morph sum_to(value: Int) {
    thirsty (value > 0) { return value + sum_to(value - 1) }
    return 0
}
drink total = make(4)
pour total(value: 2)
pour total(factor: 2, value: 3, adjust: 1)
pour sum_to(4)
"""
    parsed, errors, _ = _check_source(program)
    assert not errors
    for label, source in (("source", program), ("formatted", format(parsed))):
        work = tmp_path / label
        entry, artifact, policy = compile_program(work, source)
        run_both(work, entry, artifact, policy, output="14\n8\n10\n")
        manifest = json.loads(entry.with_suffix(".manifest.json").read_text("utf-8"))
        total = next(fn for fn in manifest["functions"] if fn["name"] == "total")
        assert total["defaulted_parameters"] == ["adjust", "factor"]
        assert total["return_type"] is None


def test_source_module_morph_checks_nominal_types_before_its_body(tmp_path):
    transforms = write(
        tmp_path / "transforms.thirsty",
        """struct Reading { value: Int }
morph adjust(item: Reading, step: Int = 2) {
    pour "accepted"
    item.value + step
}
""",
    )
    program = """import "transforms.thirsty" as transforms
struct Reading { value: Int }
drink adjust: Any = transforms.adjust
pour transforms.adjust(item: transforms.Reading(4))
spillage { adjust(Reading(4)); pour "unexpected" }
error { pour "wrong declaration" }
spillage { adjust(transforms.Reading(4), "two"); pour "unexpected" }
error { pour "wrong argument type" }
pour adjust(step: 3, item: transforms.Reading(5))
"""
    policy = (
        f'when action == "import" and target == {json.dumps(str(transforms))} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, policy),
        output="accepted\n6\nwrong declaration\nwrong argument type\naccepted\n8\n",
    )


@pytest.mark.parametrize(
    ("declaration", "call"),
    [
        (
            "glass forward(stage: Any) effects [] { stage() }\n"
            "morph invoke() { publish() }\n",
            "forward(invoke)",
        ),
        (
            "glass make() effects [] {\n"
            "    morph invoke(stage: Any) { stage() }\n"
            "    return invoke\n"
            "}\n"
            "drink invoke: Any = make()\n",
            "invoke(publish)",
        ),
    ],
    ids=["caller-bound", "definer-bound"],
)
def test_morph_keeps_callers_and_definers_effect_bounds(tmp_path, declaration, call):
    program = (
        'glass publish() effects [write "stdout"] { pour "blocked" }\n'
        + declaration
        + f'cleanup {{ spillage {{ {call} }} error {{ pour "caught" }} }}'
        ' finally { pour "finalized" }\n'
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        output="",
        error="declared bound",
    )


def test_morph_uses_host_policy_and_attributes_the_effect_in_manifest(tmp_path):
    program = """module transforms: governed
morph publish(value: String = "blocked") { pour value }
publish()
"""
    source, artifact, policy = compile_program(tmp_path, program, "when true => DENY\n")
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="governance denied"
    )
    manifest = json.loads(source.with_suffix(".manifest.json").read_text("utf-8"))
    assert {
        "action": "write",
        "target": "stdout",
        "source": "pour",
        "function": "publish",
    } in manifest["required_capabilities"]


def test_recursive_morph_uses_the_host_call_depth_limit(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path, "morph recurse(value: Int) { recurse(value) }\npour recurse(1)\n"
    )
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-call-depth",
            "4",
            code=1,
            output="",
            error="call depth limit exceeded",
        )


def test_morph_cannot_replace_a_hoisted_function_binding():
    _, errors, _ = _check_source("morph adjust() { 1 }\nglass adjust() { 2 }\n")
    assert any(error.code == "E010" for error in errors)

"""Callable choices stay checked across direct calls, pipelines and guarded reads."""

from pathlib import Path

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.typesys import FunctionType, IntType, StringType, ValueChoiceType

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write
from .test_value_choice_conformance import inspect_source

STAGES = """glass triple(n: Int) -> Int { return n * 3 }
drink stages = [triple, "text"]
"""
MIXED = STAGES + "drink position = 1\ndrink selected = stages[position]\n"


def test_known_mixed_choices_preserve_callable_and_fallback_result_types():
    checker, _, diagnostics = inspect_source(
        MIXED
        + "drink piped = 4 | selected\n"
        + "drink alias = 4 |> selected\n"
        + "drink result = 4 -> selected\n"
    )
    assert not diagnostics

    def inferred(name):
        return checker.scope.lookup(name)["type"]

    choices = inferred("selected")
    assert isinstance(choices, ValueChoiceType)
    assert {type(option) for option in choices.alternatives} == {
        FunctionType,
        StringType,
    }
    assert inferred("piped") == inferred("alias") == IntType()
    assert inferred("result") == ValueChoiceType((IntType(), StringType()))


@pytest.mark.parametrize("operator", ["|", "|>", "->"])
def test_all_stages_check_the_argument_and_number_of_parameters(operator):
    _, _, errors = inspect_source(MIXED + f'pour "x" {operator} selected')
    assert [e.code for e in errors] == ["E021"]
    two_args = MIXED.replace("(n: Int)", "(n: Int, extra: Int)")
    _, _, errors = inspect_source(two_args + f"pour 4 {operator} selected")
    assert [e.code for e in errors] == ["E030"]
    assert errors[0].span == (5, 6, 5, 17 + len(operator))
    assert errors[0].message == "Call arity mismatch for selected (expected 2, got 1)"


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("pour selected(4)", "E031"),
        ("thirsty (selected is String) { pour selected(4) }", "E031"),
        ("drink result: Int = 4 -> selected", "E021"),
        ("drink result: String = 4 |> selected", "E021"),
        ("drink result: Callable[Int, Int] = selected", "E021"),
    ],
)
def test_known_bad_alternative_cannot_be_ignored(statement, code):
    for position in (0, 1):
        source = MIXED.replace("position = 1", f"position = {position}")
        _, _, errors = inspect_source(source + statement)
        assert [error.code for error in errors] == [code]


def test_guard_does_not_freeze_the_type_of_a_mutable_binding():
    guard = "thirsty (not (selected is String)) { pour selected(4) }"
    _, _, errors = inspect_source(MIXED + guard)
    assert not errors
    _, _, errors = inspect_source(
        MIXED.replace("drink selected", "drink mut selected") + guard
    )
    assert [error.code for error in errors] == ["E031"]


def test_manual_mixed_choices_run_on_both_hosts(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Choosing a pipeline stage\n", 1
    )[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="12\n12\n12\n4\ntext\ntext!\n",
    )


@pytest.mark.parametrize(("position", "code", "output"), [(0, 0, "12\n"), (1, 1, "")])
def test_explicit_any_defers_callability_to_each_host(tmp_path, position, code, output):
    source = MIXED.replace("position = 1", f"position = {position}")
    source += "drink forced: Any = selected\npour forced(4)\n"
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=code,
        output=output,
        error="callable" if code else None,
    )


@pytest.mark.parametrize(
    ("source", "label"),
    [
        ("glass identity(x: Int) -> Int { return x }\nidentity()", "identity"),
        ('(glass(x: Int) { return "private body" })()', "anonymous function"),
        (
            'glass id(x: Int) -> Int { return x }\ndrink ops = {"private key": id}\nops["private key"]()',
            "ops[...]",
        ),
        (
            "struct Box { run: Callable[Int, Int] }\nglass id(x: Int) -> Int { return x }\ndrink box = Box(id)\nbox.run()",
            "box.run",
        ),
        ("(glass*(n: Int) { yield n })()", "anonymous generator"),
        ("[glass(n: Int) { return n }][0]()", "indexed value"),
        (
            "struct Box { op: Callable[Int, Int] }\n"
            "glass id(n: Int) -> Int { return n }\n"
            "Box(id).op()",
            "op",
        ),
        ("struct Box { count: Int }\nnew Box()", "Box"),
        (
            "(glass(x: Int) -> Int { return x } or glass(x: Int) -> Int { return x })()",
            "selected callable",
        ),
    ],
)
def test_call_diagnostic_uses_a_label_without_rendering_the_expression(source, label):
    _, errors, _ = cli._check_source(source + "\n")
    assert [error.code for error in errors] == ["E030"]
    assert errors[0].message == f"Call arity mismatch for {label} (expected 1, got 0)"


def test_multiline_callee_body_stays_out_of_build_diagnostics(tmp_path):
    program = write(
        tmp_path / "main.thirsty", '(glass(x: Int) {\n    return "private body"\n})()\n'
    )
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    error = launch(
        tmp_path, "build", program, "--policy", policy, code=1, output="", error="E030"
    )
    assert "private body" not in error.stderr
    assert "anonymous function" in error.stderr
    assert not program.with_suffix(".js").exists()
    assert not program.with_suffix(".manifest.json").exists()


def test_default_range_in_arity_message():
    source = "glass choose(n: Int, k: Int = 1) -> Int { return n + k }\nchoose()"
    _, _, errors = inspect_source(source)
    assert [e.code for e in errors] == ["E030"]
    assert (
        errors[0].message == "Call arity mismatch for choose (expected 1 to 2, got 0)"
    )

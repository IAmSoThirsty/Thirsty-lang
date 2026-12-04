"""Parity for lazy, typed, replayable integer ranges."""

import pytest

from utf.thirsty_lang.governed_values import NATIVE_MARKER, project_governed_context
from utf.thirsty_lang.range_value import RangeValue

from .test_branch_narrowing import check
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write

IMPORT = 'import "thirst::range" as ranges\n'
WRITE = 'when action == "write" and target == "stdout" => ALLOW\n'
ALLOW = (
    'when action == "import" and target == "thirst::range" => ALLOW\n'
    + WRITE
    + "when true => DENY\n"
)


def test_lazy_range_reuses_bounds_across_iterations_and_hosts(tmp_path):
    source = (
        IMPORT
        + """glass select() -> Range effects [] {
    return ranges.between(5, -1, -2)
}
drink values: Range = select()
drink odds: Reservoir[Int] = [n for n in values]
drink indexed: Dict[String, Int] = {"middle": n for n in values thirsty n == 3}
for n in values { pour n }
pour odds
pour indexed["middle"]
pour values.start + values.stop + values.step
pour values
pour values == ranges.between(5, -1, -2)
pour [n for n in ranges.between(1, 0)]
pour [n for n in ranges.between(3, 3, -1)]
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="5\n3\n1\n[5, 3, 1]\n3\n2\nRange(start=5, stop=-1, step=-2)\nTrue\n[]\n[]\n",
    )


def test_early_return_from_huge_range_does_not_materialize(tmp_path):
    start = 10**65
    source = (
        IMPORT
        + f"""glass first(values: Range) -> Int effects [] {{
    for n in values {{ return n }}
    return 0
}}
pour first(ranges.between({start}, {10**100}))
"""
    )
    run_both(tmp_path, *compile_program(tmp_path, source, ALLOW), output=f"{start}\n")


@pytest.mark.parametrize(
    "body",
    [
        "for item in ranges.between(0, 10000000000) {}",
        "drink ignored = [n for n in ranges.between(0, 10000000000) thirsty false]",
        'drink ignored = {"never": n for n in ranges.between(0, 10000000000) thirsty false}',
    ],
)
def test_lazy_advances_share_execution_budget(tmp_path, body):
    source = (
        IMPORT
        + f"""spillage {{ {body} }}
error {{ pour "caught" }}
pour "continued"
"""
    )
    path, artifact, policy = compile_program(tmp_path, source, ALLOW)
    for command, entry in (("run", path), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "test",
            "--max-steps",
            25,
            code=1,
            output="",
            error="step limit exceeded",
        )


@pytest.mark.parametrize(
    "case",
    [
        "ranges.between(0, 3, 0)",
        "ranges.between(invalid, 3)",
        f"ranges.between(0, {2**4096})",
        "accept(invalid)",
        "broken()",
        "instance.step = 0",
    ],
)
def test_dynamic_range_rejects_invalid_inputs_and_mutation(tmp_path, case):
    source = (
        IMPORT
        + """drink invalid: Any = true
glass accept(value: Range) {}
glass broken() -> Range { return invalid }
drink instance: Any = ranges.between(0, 3)
"""
        + f"spillage {{ {case} }}\n"
        + """
error { pour "invalid" }
pour instance.step
"""
    )
    run_both(tmp_path, *compile_program(tmp_path, source, ALLOW), output="invalid\n1\n")


@pytest.mark.parametrize(
    ("snippet", "code"),
    [
        ("ranges.between(true, 4)", "E021"),
        ("ranges.between(4)", "E030"),
        ("drink bad: String = ranges.between(1, 2)", "E021"),
        ("for n in ranges.between(1, 2) { drink bad: String = n }", "E021"),
    ],
)
def test_range_checker_validates_call_and_iteration(snippet, code):
    assert any(error.code == code for error in check(IMPORT + snippet))


def test_range_import_remains_a_separate_effect(tmp_path):
    source = IMPORT + "for n in ranges.between(1, 3) { pour n }\n"
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + "when true => DENY\n"),
        code=2,
        output="",
        error="governance denied",
    )


def test_transitive_module_can_supply_a_range(tmp_path):
    write(
        tmp_path / "numbers.thirsty",
        IMPORT
        + "glass interval() -> Range effects [] { return ranges.between(0, 4) }\n",
    )
    source = (
        'import "numbers.thirsty" as numbers\npour [n for n in numbers.interval()]\n'
    )
    path, artifact, policy = compile_program(tmp_path, source)
    run_both(tmp_path, path, artifact, policy, output="[0, 1, 2, 3]\n")


def test_governed_context_projects_bounds_without_enumeration():
    bounds = RangeValue(0, 10**100)
    assert project_governed_context({"bounds": bounds}) == {
        "bounds": {
            NATIVE_MARKER: {
                "profile": "thirsty.native-value.v1",
                "kind": "range",
                "name": "Range",
            },
            "start": 0,
            "stop": 10**100,
            "step": 1,
        }
    }



def test_initialized_range_bindings_validate_later_writes(tmp_path):
    source = IMPORT + """drink fake: Any = {"start": 0, "stop": 3, "step": 1}
spillage {
    drink rejected: Range = fake
    pour "accepted initializer"
}
error { pour "refused initializer" }
drink mut values: Range = ranges.between(1, 4)
glass overwrite() { values = fake }
spillage { values = fake; pour "accepted direct write" }
error { pour "refused direct write" }
spillage { overwrite(); pour "accepted captured write" }
error { pour "refused captured write" }
pour [i for i in values]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="refused initializer\nrefused direct write\nrefused captured write\n[1, 2, 3]\n",
    )


def test_guest_nominal_range_shadows_builtin_annotation(tmp_path):
    source = IMPORT + """struct Range { start: Int }
glass consume(item: Range) -> Int { return item.start }
drink literal: Range = Range(7)
pour consume(literal)
drink builtin: Any = ranges.between(0, 3)
spillage { consume(builtin); pour "wrong nominal accepted" }
error { pour "separate identities" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="7\nseparate identities\n",
    )


def test_range_fields_accept_only_bounds_from_the_trusted_constructor(tmp_path):
    source = IMPORT + """struct Row { values: Range }
drink fake: Any = {"start": 0, "stop": 3, "step": 1}
drink row = Row(ranges.between(1, 4))
spillage { Row(fake); pour "accepted fake field" }
error { pour "refused constructor" }
spillage { row.values = fake; pour "accepted field write" }
error { pour "refused mutation" }
pour [n for n in row.values]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="refused constructor\nrefused mutation\n[1, 2, 3]\n",
    )

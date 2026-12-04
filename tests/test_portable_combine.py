"""Portable combined values retain evaluation order and effect limits."""

import pytest

from utf.thirsty_lang.cli import _check_source

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_boolean_combine_evaluates_both_operands_in_order(tmp_path):
    source = """drink mut trace: String = ""
glass mark(label: String, value: Bool) -> Bool {
    trace = trace + label
    return value
}
pour (mark("A", false) ^ mark("B", true))
pour (mark("C", true) || mark("D", false))
pour trace
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="False\nTrue\nABCD\n")


def test_combined_collections_are_fresh_shallow_and_ordered(tmp_path):
    source = """import "thirst::collections" as coll

drink first: Dict[String, Int] = {"a": 1, "b": 2}
drink second: Dict[String, Int] = {"a": 9, "c": 3}
drink joined: Dict[String, Int] = first || second
pour (coll.keys(joined) == ["a", "b", "c"])
pour joined.a
joined.b = 8
pour first.b

drink left: Reservoir[Reservoir[Int]] = [[4]]
drink right: Reservoir[Reservoir[Int]] = [[5]]
drink combined: Reservoir[Reservoir[Int]] = left ^ right
combined[0][0] = 7
pour left[0][0]
combined[0] = [8]
pour left[0][0]
pour combined[1][0]
glass replace(target: Any) { target[0] = "wrong" }
spillage { replace(combined[1]); pour "unexpected" }
error { pour "nested contract held" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="True\n9\n2\n7\n7\n5\nnested contract held\n",
    )


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("pour (true || [1])", "E022"),
        ("drink value: Int = [1] ^ [2]", "E021"),
        ('drink value: String = {"x": 1} || {"y": 2}', "E021"),
    ],
)
def test_known_combinations_keep_their_type_information(source, code):
    _, diagnostics, _ = _check_source(source)
    assert any(item.code == code for item in diagnostics), diagnostics


@pytest.mark.parametrize("operator", ["^", "||"])
def test_mixed_dynamic_operands_cannot_satisfy_governed_predicate(tmp_path, operator):
    source = (
        f"glass guarded(left: Any, right: Any) requires left {operator} right {{\n"
        '    pour "unreachable"\n'
        "}\n"
        'spillage { guarded(true, [1]) } error { pour "unexpected recovery" }\n'
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="",
        error="governance denied",
    )


@pytest.mark.parametrize(
    ("setup", "operation"),
    [
        ("drink clean = [0] * 120", "clean ^ clean"),
        (
            "drink clean = "
            + "{"
            + ", ".join(f'"{index}": 0' for index in range(36))
            + "}",
            "clean || clean",
        ),
    ],
)
def test_collection_copy_work_spends_the_execution_budget(tmp_path, setup, operation):
    source, artifact, policy = compile_program(
        tmp_path,
        setup
        + '\npour "prepared"\n'
        + f'spillage {{ drink joined = {operation}; pour "copied" }}'
        + ' error { pour "unexpected recovery" }\n',
    )
    run_both(tmp_path, source, artifact, policy, output="prepared\ncopied\n")
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            "133",
            code=1,
            output="prepared\n",
            error="step limit exceeded",
        )

"""Reservoir comprehensions preserve iteration order, scope, and host authority."""

import pytest

from utf.shadow_thirst.core import CanonicalConvergenceAnalyzer, ShadowModule
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.proof_obligations import extract_proof_obligations

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_input_once_filter_first_and_projection_only_for_selected_values(tmp_path):
    source = """glass input_values() -> Reservoir[Int] { pour "source"; return [1, 2, 3] }
glass keep(n: Int) -> Bool { pour n; return n > 1 }
glass scale(n: Int) -> Int { pour "selected"; return n * 10 }
drink scaled: Reservoir[Int] = [scale(n) for n in input_values() thirsty keep(n)]
pour scaled
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="source\n1\n2\nselected\n3\nselected\n[20, 30]\n",
    )


def test_nested_bindings_and_returned_closures_keep_their_own_iteration(tmp_path):
    source = """drink item = [1, 2]
drink grid = [[item + offset for offset in [10, 20]] for item in item]
drink callbacks = [glass() -> Int { return n } for n in [4, 7]]
pour grid
pour item
pour callbacks[0]()
pour callbacks[1]()
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="[[11, 21], [12, 22]]\n[1, 2]\n4\n7\n",
    )


def test_filters_narrow_results_and_preserve_fresh_container_contracts(tmp_path):
    source = """glass successes(rows: Reservoir[Result[Int, String]]) -> Reservoir[Int] {
    return [row.value for row in rows thirsty row.is_ok]
}
drink widened: Reservoir[Float] = [n for n in [2, 3]]
push(widened, 4.5)
pour widened
pour successes([result ok(4), result err("skip"), result ok(7)])
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="[2, 3, 4.5]\n[4, 7]\n"
    )


def test_string_and_dictionary_iteration_reuse_existing_order(tmp_path):
    source = """for letter in [char for char in "A🐟B" thirsty char != "B"] {
    pour letter
}
for key in [label for label in {"z": 1, "a": 2}] { pour key }
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="A\n🐟\nz\na\n")


def test_pure_defaults_can_use_earlier_parameters_and_local_iteration_names(tmp_path):
    source = """glass fold(seed: Int, values: Reservoir[Int] = [n + seed for n in [2, 3] thirsty n > 2], n: Int = 5) -> Int {
    return values[0] + n
}
pour fold(1)
pour fold(2, n: 7)
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="9\n12\n")


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("drink values = [item for item in 7]", "E025"),
        ("drink values = [item for item in [1] thirsty item]", "E024"),
        ("drink values = [item for item in [1]]\npour item", "E011"),
        ("drink values = [item for item in [1] thirsty]", "E901"),
        ("drink values = [item for item in [1] for too in [2]]", "E901"),
        (
            "drink inner: Reservoir[Int] = [1]\n"
            "drink values: Reservoir[Reservoir[Float]] = [item for item in [inner]]",
            "E021",
        ),
        (
            "glass invalid(values = [length(x) for x in [[1]]]) { return values }",
            "E901",
        ),
    ],
)
def test_invalid_comprehensions_are_diagnosed_at_source(source, code):
    assert any(error.code == code for error in check(source))


def test_formatter_keeps_nested_comprehensions_and_following_index():
    source = "drink values = [[x + y for y in [2]] for x in [1] thirsty x > 0][0]"
    formatted = format_program(parse(source))
    assert formatted == source
    assert format_program(parse(formatted)) == formatted


def test_shadow_equivalence_abstains_on_the_new_expression():
    source = "drink values = [x for x in [1]]"
    verdict = CanonicalConvergenceAnalyzer().analyze(
        ShadowModule(name="reservoir", shadow_code=source, canonical_code=source)
    )
    assert not verdict.passed
    assert "does not support AST node ReservoirComprehension" in verdict.message


def test_proof_inventory_sees_calls_in_all_comprehension_operands():
    source = """module reports: governed
import "thirst::fs" as fs
drink contents = [fs.read_file(path) for path in fs.list_dir("input") thirsty fs.exists(path)]
"""
    report = extract_proof_obligations(parse(source), source, "reports.thirsty")
    assert {item["function"] for item in report["stdlib_sensitive_calls"]} == {
        "read_file",
        "list_dir",
        "exists",
    }


@pytest.mark.parametrize(
    "expression",
    [
        "[n for n in publish([1])]",
        "[n for n in [1] thirsty publish(true)]",
        "[publish(n) for n in [1]]",
    ],
)
def test_policy_denial_is_terminal_from_each_part_of_the_expression(
    tmp_path, expression
):
    source = f"""glass publish(value) {{ pour "unexpected"; return value }}
spillage {{ drink result = {expression} }} error {{ pour "should not recover" }}
pour "should not continue"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, "when true => DENY\n"),
        code=2,
        output="",
        error="governance denied",
    )


def test_dynamic_callbacks_retain_the_bound_and_skipped_projection_has_no_effect(
    tmp_path,
):
    source = """glass emit(value) { pour "unexpected"; return value }
glass restricted(operation, selected: Bool) effects [] {
    return [operation(n) for n in [0] thirsty selected]
}
restricted(emit, false)
restricted(emit, true)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="",
        error="declared bound",
    )


def test_ordinary_iteration_failure_restores_the_outer_binding(tmp_path):
    source = """drink item = 9
drink unavailable: Any = 42
glass project(value: Int) -> Int { throw "failure" }
spillage { drink result = [item for item in unavailable] } error { pour item }
spillage { drink result = [project(item) for item in [1]] } error { pour item }
pour item
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="9\n9\n9\n")


def test_standalone_build_refuses_to_lower_a_comprehension(tmp_path):
    source = tmp_path / "program.thirsty"
    source.write_text("drink values = [n for n in [1, 2]]", encoding="utf-8")
    launch(
        tmp_path,
        "build",
        source,
        "--allow-governance-loss",
        code=1,
        output="",
        error="does not support ReservoirComprehension",
    )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()


def test_filter_only_iterations_count_against_the_host_limit(tmp_path):
    text = "x" * 200
    source = f"""spillage {{
    drink result = [char for char in "{text}" thirsty false]
}} error {{ pour "should not recover" }}
pour "should not continue"
"""
    path, artifact, policy = compile_program(tmp_path, source)
    for command, entry in (("run", path), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            36,
            code=1,
            output="",
            error="step limit exceeded",
        )

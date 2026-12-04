"""Portable semantics for chained comprehension clauses."""

import pytest

from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.proof_obligations import extract_proof_obligations
from utf.thirsty_lang.source_limits import MAX_SYNTAX_DEPTH

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_each_filter_controls_the_next_source_and_projection(tmp_path):
    program = """glass rows() -> Reservoir[Int] { pour "outer"; return [1, 2, 3] }
glass selected(n: Int) -> Bool { pour n; return n > 1 }
glass columns(n: Int) -> Reservoir[Int] { pour "inner"; return [0, n] }
glass emit(n: Int) -> Int { pour "emit"; return n }
drink values: Reservoir[Int] = [emit(row * 10 + column) for row in rows() thirsty selected(row) for column in columns(row) thirsty column > 0]
pour values
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="outer\n1\n2\ninner\nemit\n3\ninner\nemit\n[22, 33]\n",
    )


def test_later_binding_shadows_only_after_its_source_and_closures_keep_values(tmp_path):
    program = """drink n = 99
drink callbacks = [glass() -> Int { return n } for n in [2, 5] for n in [n + 1, n + 2]]
pour callbacks[0]()
pour callbacks[1]()
pour callbacks[2]()
pour callbacks[3]()
pour n
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="3\n4\n6\n7\n99\n")


def test_filter_narrowing_and_data_only_defaults_flow_into_later_clauses(tmp_path):
    program = """glass flatten(rows: Reservoir[Result[Reservoir[Int], String]]) -> Reservoir[Int] {
    return [value for row in rows thirsty row.is_ok for value in row.value]
}
glass pick(seed: Int, values: Reservoir[Int] = [column for row in [seed] for column in [row + 1]]) -> Int {
    return values[0]
}
pour flatten([result ok([4, 5]), result err("skip"), result ok([6])])
pour pick(8)
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="[4, 5, 6]\n9\n")


def test_dictionary_order_and_duplicate_key_precede_value_effects(tmp_path):
    program = """glass tag(value: String) -> String { pour value; return value }
glass payload(value: Int) -> Int { pour value; return value }
drink mapping: Dict[String, Int] = {prefix + label: 1 for prefix in ["a", "b"] for label in ["1", "2"]}
for key in mapping { pour key }
spillage {
    drink invalid = {tag(group): payload(item) for group in ["x", "y"] for item in [1, 2]}
} error { pour "duplicate" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="a1\na2\nb1\nb2\nx\n1\nx\nduplicate\n",
    )


def test_nested_generator_cursors_close_inside_out_after_ordinary_failure(tmp_path):
    program = """glass* rows() -> Unfold[Int] {
    cleanup { yield 1; yield 2 } finally { pour "outer closed" }
}
glass* cells(n: Int) -> Unfold[Int] {
    cleanup { yield n; yield n + 1 } finally { pour "inner closed" }
}
glass fail(n: Int) -> Int { throw "projection" }
spillage {
    drink values = [fail(cell) for row in rows() for cell in cells(row)]
} error (failure) { pour failure }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="inner closed\nouter closed\nprojection\n",
    )


def test_policy_denial_inside_a_later_source_is_terminal(tmp_path):
    program = """glass denied() -> Reservoir[Int] { pour "forbidden"; return [1] }
glass* rows() -> Unfold[Int] {
    cleanup { yield 1 } finally { pour "finalizer" }
}
spillage { drink values = [cell for row in rows() for cell in denied()] }
error { pour "unexpected recovery" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, "when true => DENY\n"),
        code=2,
        output="",
        error="governance denied",
    )


@pytest.mark.parametrize(
    ("program", "code"),
    [
        ("drink values = [b for a in [1] for b in a]", "E025"),
        ("drink values = [b for a in [1] for b in [a] thirsty b]", "E024"),
        ("drink values = [b for a in [1] thirsty b > 0 for b in [a]]", "E011"),
        ("drink values = [b for a in [1] for b in [a]]\npour b", "E011"),
        (
            "glass invalid(values = [b for a in [1] for b in length([a])]) { return values }",
            "E901",
        ),
    ],
)
def test_invalid_later_clauses_are_checked_in_their_own_scope(program, code):
    assert any(issue.code == code for issue in check(program))


def test_frontend_bounds_flat_chains_and_nested_active_clause_depth():
    clause = " for item in [1]"
    flat = "drink values = [item" + clause * (MAX_SYNTAX_DEPTH + 1) + "]"
    layer = clause * (MAX_SYNTAX_DEPTH // 2)
    nested = "drink values = [[[item" + layer + "]" + layer + "]" + layer + "]"
    for program in (flat, nested):
        assert any(issue.code == "E902" for issue in check(program))


def test_formatter_and_proof_inventory_visit_every_clause():
    program = """module report: governed
import "thirst::fs" as fs
drink reports = [fs.read_file(file) for folder in fs.list_dir("input") thirsty folder != "" for file in fs.read_bytes(folder) thirsty fs.exists(file)]
"""
    tree = parse(program)
    formatted = format_program(tree)
    assert "for file in fs.read_bytes(folder) thirsty fs.exists(file)" in formatted
    assert format_program(parse(formatted)) == formatted
    report = extract_proof_obligations(tree, program, "report.thirsty")
    functions = {item["function"] for item in report["stdlib_sensitive_calls"]}
    assert functions == {"read_file", "list_dir", "read_bytes", "exists"}


def test_later_iterations_that_are_filtered_out_still_consume_steps(tmp_path):
    text = "x" * 200
    program = f"""spillage {{
    drink result = [cell for row in [1, 2] for cell in "{text}" thirsty false]
}} error {{ pour "should not recover" }}
pour "should not continue"
"""
    source, artifact, policy = compile_program(tmp_path, program)
    for host, target in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            target,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            46,
            code=1,
            output="",
            error="step limit exceeded",
        )

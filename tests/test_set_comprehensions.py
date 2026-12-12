"""Ordered set projections share checked iteration, authority and execution limits."""

from pathlib import Path

import pytest

from utf.shadow_thirst.core import CanonicalConvergenceAnalyzer, ShadowModule
from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.expression_instructions import (
    ReservoirComprehensionInstruction,
    SetComprehensionInstruction,
)
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.proof_obligations import extract_proof_obligations
from utf.thirsty_lang.source_limits import MAX_SYNTAX_DEPTH
from utf.thirsty_lang.typesys import BoolType, IntType, SetType

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_comprehension_limits import run_capped
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_documented_set_comprehension_and_formatter(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    excerpt = guide.read_text(encoding="utf-8").split(
        "## Ordered set comprehensions\n", 1
    )[1]
    example = excerpt.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    formatted = format_program(parse(example))
    assert format_program(parse(formatted)) == formatted
    run_both(tmp_path, *compile_program(tmp_path, formatted), output="read\nwrite\n")


def test_scoped_set_projection_preserves_checked_operands():
    source = "drink ids = {n + k for n in [1, 2] thirsty n > 0 for k in [n]}"
    module = check_module_ir(parse(source))
    expr = module.program.stmts[0].init_expr
    fact = module.expression_instruction(expr, SetComprehensionInstruction)
    first, second = fact.clauses
    assert fact.projection is expr.projection
    assert first.iterable is expr.iterable
    assert first.condition is expr.condition
    assert isinstance(first.condition_type, BoolType)
    assert isinstance(second.element_type, IntType)
    assert second.iterable is expr.following[0].iterable
    assert fact.result_type == SetType(IntType())
    with pytest.raises(
        ValueError, match="Missing checked ReservoirComprehensionInstruction"
    ):
        module.expression_instruction(expr, ReservoirComprehensionInstruction)


def test_duplicate_projections_and_mixed_keys_keep_first_representative(tmp_path):
    program = """glass project(n: Int) -> Int { pour n; return n % 2 }
drink parity: Set[Int] = {project(n) for n in [3, 2, 5, 2]}
drink mixed = {v for v in [-0.0, false, 0, "ok", "ok"]}
drink groups: Set[Set[Int]] = {{n for n in group} for group in [[1, 2], [2, 1], [3]]}
drink names: Dict[Set[Int], String] = {parity: "matched"}
pour parity
pour mixed
pour groups
pour names[{n for n in [0, 1]}]
pour {}
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="3\n2\n5\n2\nset([1, 0])\nset([-0.0, 'ok'])\nset([set([1, 2]), set([3])])\nmatched\n{}\n",
    )


def test_filter_narrows_defaults_and_shadowing_stay_scoped(tmp_path):
    program = """glass successes(data: Reservoir[Result[Int, String]]) -> Set[Int] {
    return {r.value for r in data thirsty r.is_ok}
}
glass select(seed: Int, items: Set[Int] = {seed for seed in [seed, seed + 1]}) -> Set[Int] {
    return items
}
drink seed = 8
pour select(seed)
pour successes([result ok(2), result err("skip"), result ok(2)])
pour seed
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="set([8, 9])\nset([2])\n8\n",
    )


def test_invalid_dynamic_projection_closes_producer_before_later_effects(tmp_path):
    program = """glass* rows() -> Unfold[Int] {
    cleanup { yield 1; yield 2; pour "unexpected" } finally { pour "closed" }
}
glass project(n: Int) -> Any { pour n; return [n] }
drink n = 77
spillage { drink invalid = {project(n) for n in rows()} } error { pour n }
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="1\nclosed\n77\n")


def test_repeated_values_still_consume_projection_capacity(tmp_path):
    program = """glass record(n: Int) -> Int { pour n; return 1 }
drink mut result: Set[Int] = {n for n in [9]}
spillage { result = {record(n) for n in [1, 2, 3]} } error (failure) { pour failure }
pour result
"""
    run_capped(
        tmp_path,
        program,
        2,
        output="1\n2\nComprehension result limit exceeded\nset([9])\n",
    )


def test_zero_capacity_skips_filtered_projections(tmp_path):
    run_capped(
        tmp_path, "pour {n for n in [1, 2] thirsty false}", 0, output="set([])\n"
    )


@pytest.mark.parametrize(
    "expr",
    [
        "{n for n in publish([1])}",
        "{n for n in [1] thirsty publish(true)}",
        "{publish(n) for n in [1]}",
    ],
)
def test_policy_denial_in_a_set_comprehension_is_terminal(tmp_path, expr):
    program = f"""glass publish(v) {{ pour "unexpected"; return v }}
spillage {{ drink result = {expr} }} error {{ pour "recovered" }}
pour "continued"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, "when true => DENY\n"),
        code=2,
        output="",
        error="governance denied",
    )


def test_set_projection_cannot_widen_callback_effects(tmp_path):
    program = """glass emit(value) { pour "unexpected"; return value }
glass restricted(operation) effects [] { return {operation(n) for n in [1]} }
restricted(emit)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        output="",
        error="declared bound",
    )


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("drink s = {n for n in 1}", "E025"),
        ("drink s = {n for n in [1] thirsty n}", "E024"),
        ("drink s = {n for n in [1]}\npour n", "E011"),
        ("drink s = {n for n in [1]", "E901"),
        ("drink s = {n for n in [1] thirsty}", "E901"),
        ("drink s = {1, 2}", "E901"),
        ("drink s = {1: 1, n for n in [1]}", "E901"),
        ("drink s: Set[String] = {n for n in [1]}", "E021"),
        ("drink s = {n for n in [1]}\nfor n in s { drink v: Bool = n }", "E021"),
        ("glass f(items = {length(n) for n in [[1]]}) { return items }", "E901"),
    ],
)
def test_type_errors_and_malformed_syntax(source, code):
    assert any(e.code == code for e in check(source))


@pytest.mark.parametrize(
    "expression",
    [
        "{[x] for x in [1]}",
        "{x for x in [1, [2]]}",
        "{{x: 1} for x in [1]}",
    ],
)
def test_known_mutable_members_are_rejected_before_execution(expression):
    errors = check("drink items = " + expression)
    assert any("immutable collection keys" in e.message for e in errors)


def test_nested_clauses_and_proof_inventory():
    layer = " for n in [1]" * (MAX_SYNTAX_DEPTH // 2)
    source = "drink s = {{{n" + layer + "}" + layer + "}" + layer + "}"
    assert any(e.code == "E902" for e in check(source))
    source = """module report: governed
import "thirst::fs" as fs
drink files = {fs.read_file(file) for file in fs.list_dir("input") thirsty fs.exists(file)}
"""
    report = extract_proof_obligations(parse(source), source, "report.thirsty")
    assert {item["function"] for item in report["stdlib_sensitive_calls"]} == {
        "list_dir",
        "exists",
        "read_file",
    }


def test_unsupported_targets_do_not_silently_lower_sets(tmp_path):
    program = "drink items = {n for n in [1]}"
    verdict = CanonicalConvergenceAnalyzer().analyze(
        ShadowModule(name="sets", shadow_code=program, canonical_code=program)
    )
    assert not verdict.passed
    assert "does not support AST node SetComprehension" in verdict.message
    source = tmp_path / "set.thirsty"
    source.write_text(program, encoding="utf-8")
    launch(
        tmp_path,
        "build",
        source,
        "--allow-governance-loss",
        code=1,
        output="",
        error="does not support SetComprehension",
    )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()

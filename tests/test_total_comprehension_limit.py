"""Aggregate comprehension work is charged to the live run before projection."""

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_COMPREHENSION_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch


def run_budgeted(root, program, total, *, local=10, **expected):
    source, artifact, policy = compile_program(root, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "total-test",
            "--max-comprehension-entries",
            local,
            "--max-total-comprehension-entries",
            total,
            **expected,
        )


def stopped(root, program, total, *, output=""):
    run_budgeted(
        root,
        program,
        total,
        code=1,
        output=output,
        error=TOTAL_COMPREHENSION_LIMIT_ERROR,
    )


def test_all_result_kinds_and_duplicates_share_one_budget(tmp_path):
    program = """glass publish(n: Int) -> Int { pour n; return n }
drink values = [n for n in [1, 2] thirsty n > 1]
drink tags = {n for n in [3, 3]}
drink index = {publish(n): publish(n) for n in [4]}
spillage { drink over = [publish(n) for n in [5]] } error { pour "recovered" }
pour "continued"
"""
    stopped(tmp_path, program, 4, output="4\n4\n")


def test_outer_row_reserves_before_nested_projection(tmp_path):
    program = """glass emit(n: Int) -> Int { pour n; return n }
drink result = [[emit(n) for n in [1, 2]] for k in [0]]
"""
    stopped(tmp_path, program, 2, output="1\n")


def test_projection_failure_does_not_refund_reserved_work(tmp_path):
    program = """glass fail(n: Int) -> Int { throw "failure" }
spillage { drink bad = {fail(n) for n in [1]} } error { pour "caught" }
drink next = {n: n for n in [1]}
"""
    stopped(tmp_path, program, 1, output="caught\n")


def test_imported_function_cannot_reset_the_budget(tmp_path):
    (tmp_path / "group.thirsty").write_text(
        "glass one() -> Set[Int] { return {n for n in [1]} }\n", encoding="utf-8"
    )
    program = """import "group.thirsty" as g
pour g.one()
pour g.one()
"""
    stopped(tmp_path, program, 1, output="set([1])\n")


def test_import_and_caller_spend_the_same_allowance(tmp_path):
    (tmp_path / "data.thirsty").write_text(
        "glass pick() -> Reservoir[Int] { return [n for n in [1, 2]] }\n",
        encoding="utf-8",
    )
    program = """import "data.thirsty" as data
drink first = {n: n for n in [0]}
pour data.pick()
"""
    stopped(tmp_path, program, 2)


def test_maximum_total_is_exact_on_both_hosts(tmp_path, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_COMPREHENSION_ENTRIES", "0")
    run_budgeted(tmp_path, "pour [n for n in [1]]", 2**63 - 1, output="[1]\n")


def test_exhaustion_stops_generator_without_guest_cleanup_or_recovery(tmp_path):
    program = """glass* items() -> Unfold[Int] {
    cleanup { yield 1; yield 2 } finally { pour "guest cleanup" }
}
spillage { drink result = {n for n in items()} } error { pour "recovered" }
"""
    stopped(tmp_path, program, 1)


def test_local_rejection_is_recoverable_and_does_not_charge_a_row(tmp_path):
    program = """spillage { drink bad = [n for n in [1, 2]] } error { pour "local" }
pour {n for n in [3]}
"""
    run_budgeted(tmp_path, program, 2, local=1, output="local\nset([3])\n")


def test_zero_budget_allows_filtered_rows_and_overrides_environment(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_COMPREHENSION_ENTRIES", "999")
    program = """pour {n for n in [1, 2] thirsty false}
drink bad = [n for n in [1]]
"""
    stopped(tmp_path, program, 0, output="set([])\n")


def test_host_rejects_ordinary_budget_for_shield(tmp_path):
    program = 'module status: governed\nshield {\n    pour "ready"\n}\n'
    source, artifact, policy = compile_program(tmp_path, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--max-total-comprehension-entries",
            0,
            code=1,
            output="",
            error="non-shield module",
        )


@pytest.mark.parametrize("value", [-1, True, 1.5, "0", 2**63])
def test_total_budget_requires_a_nonnegative_signed_integer(value):
    with pytest.raises(ValueError, match="max_total_comprehension_entries"):
        ExecutionLimits(max_total_comprehension_entries=value)


def test_join_cannot_increase_budget_and_new_run_starts_fresh():
    caller = ExecutionDomain(ExecutionLimits(max_total_comprehension_entries=4))
    definer = ExecutionDomain(ExecutionLimits(max_total_comprehension_entries=2))
    try:
        with pytest.raises(ExecutionStopped, match=TOTAL_COMPREHENSION_LIMIT_ERROR):
            with caller.enter():
                caller.check_comprehension_entry(0)
                with definer.enter():
                    definer.check_comprehension_entry(0)
                with pytest.raises(ExecutionStopped):
                    caller.check_comprehension_entry(0)
                caller.checkpoint()
        with caller.enter():
            for i in range(4):
                caller.check_comprehension_entry(i)
    finally:
        caller.close()
        definer.close()


def test_tighter_join_stops_immediately_if_prior_work_exceeds_its_limit():
    caller = ExecutionDomain()
    definer = ExecutionDomain(ExecutionLimits(max_total_comprehension_entries=0))
    try:
        with pytest.raises(ExecutionStopped, match=TOTAL_COMPREHENSION_LIMIT_ERROR):
            with caller.enter():
                caller.check_comprehension_entry(0)
                with definer.enter():
                    pytest.fail("over-budget domain entered")
    finally:
        caller.close()
        definer.close()

"""Ordered sets spend one result slot when retaining each distinct member."""

from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_COMPREHENSION_LIMIT_ERROR,
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch
from .test_total_sequence_limit import run_sequences

IMPORT = 'import "thirst::collections" as c\n'
COL = STDLIB_MODULES["thirst::collections"]()


def test_guide_counts_distinct_members_per_result(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Ordered set costs\n", 1)[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, program, 9, output="3\n1\n1\n")
    run_sequences(tmp_path, program, 8, stopped=True)


@pytest.mark.parametrize(
    ("expression", "cost", "output"),
    [
        ("c.set([true, 1, 1.0, false, 0])", 2, "set([True, False])"),
        ("c.set(c.set([3, 3, 4]))", 4, "set([3, 4])"),
        ("{n for n in [4, 1, 1, 2] thirsty n < 3}", 2, "set([1, 2])"),
        ("c.set([c.set([1, 2]), c.set([2, 1])])", 5, "set([set([1, 2])])"),
        ("c.unique([3, 3, 1])", 2, "[3, 1]"),
    ],
)
def test_only_first_occurrences_spend_units(tmp_path, expression, cost, output):
    program = IMPORT + f'spillage {{ pour {expression} }} error {{ pour "caught" }}\n'
    run_sequences(tmp_path, program, cost, output=output + "\n")
    run_sequences(tmp_path, program, cost - 1, stopped=True)


@pytest.mark.parametrize(
    ("op", "count", "expected"),
    [
        ("set_union", 3, "set([1, 2, 3])"),
        ("set_intersection", 1, "set([2])"),
        ("set_difference", 1, "set([1])"),
    ],
)
def test_aliased_algebra_spends_only_retained_members(tmp_path, op, count, expected):
    program = IMPORT + f"""drink combine = c.{op}
drink first = c.set([1,2,1])
drink second = c.set([2,3])
pour combine(first,second)
"""
    run_sequences(tmp_path, program, 4 + count, output=expected + "\n")
    run_sequences(tmp_path, program, 3 + count, stopped=True)


def test_zero_budget_invalid_first_key_and_empty_sets(tmp_path):
    program = IMPORT + """spillage { c.set([[]]) } error { pour "key" }
spillage { c.set_union([], []) } error { pour "type" }
drink blank = {n for n in [1] thirsty false}
pour c.set_difference(c.set(), blank)
"""
    run_sequences(tmp_path, program, 0, output="key\ntype\nset([])\n")


def test_bad_key_preserves_prior_reservations(tmp_path):
    program = IMPORT + """spillage { c.set([2, 2, []]) } error { pour "invalid" }
pour [7] * 1
"""
    run_sequences(tmp_path, program, 2, output="invalid\n[7]\n")
    run_sequences(tmp_path, program, 1, output="invalid\n", stopped=True)


@pytest.mark.parametrize(
    ("rows", "reason", "output"),
    [
        (2, TOTAL_COMPREHENSION_LIMIT_ERROR, "1\n1\n"),
        (3, TOTAL_SEQUENCE_LIMIT_ERROR, "1\n1\n2\n"),
    ],
)
def test_row_before_projection_and_distinct_slot_after_it(
    tmp_path, rows, reason, output
):
    program = """glass emit(n: Int) -> Int { pour n; return n }
spillage { pour {emit(n) for n in [1, 1, 2, 3]} } error { pour "caught" }
pour "continued"
"""
    source, artifact, policy = compile_program(tmp_path, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "set-test",
            "--max-total-comprehension-entries",
            rows,
            "--max-total-sequence-units",
            1,
            code=1,
            error=reason,
            output=output,
        )


def test_import_cannot_restart_the_result_allowance(tmp_path):
    (tmp_path / "one.thirsty").write_text(
        "glass one() -> Set[Int] { return {n for n in [1, 1]} }\n", encoding="utf8"
    )
    program = 'import "one.thirsty" as m\npour m.one()\npour m.one()\n'
    run_sequences(tmp_path, program, 1, output="set([1])\n", stopped=True)


def test_existing_sets_can_produce_empty_results_without_units():
    left = COL["set"]([1])
    right = COL["set"]([2])
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=0))
    try:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            assert not COL["set_intersection"](left, right)
            assert not COL["set_difference"](left, left)
            COL["set_union"](left, right)
    finally:
        domain.close()


def test_duplicate_visits_are_metered_even_when_no_new_member_is_needed():
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=2))
    try:
        with domain.enter():
            before = domain.remaining_steps()
            assert list(COL["set"]([7, 7, 7])) == [7]
            assert before - domain.remaining_steps() == 3
            charge_sequence_result(1)
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            # A new top-level run starts with its own two units.
            assert list(COL["set"]([7, 7, 7])) == [7]
            charge_sequence_result(2)
    finally:
        domain.close()

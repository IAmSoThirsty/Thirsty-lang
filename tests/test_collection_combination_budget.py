"""Combined collection outputs share the host's cumulative sequence allowance."""

from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    checkpoint_execution,
)
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_total_sequence_limit import run_sequences

COL = STDLIB_MODULES["thirst::collections"]()
IMPORT = 'import "thirst::collections" as c\n'


def test_combining_collections_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Combining collections\n", 1)[
        1
    ]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, example, 13, output="[1, 2, 3]\n")
    run_sequences(tmp_path, example, 12, stopped=True)


@pytest.mark.parametrize(
    ("name", "args", "units", "expected"),
    [
        ("zip", "[1, 2, 3], [4, 5]", 6, "[(1, 4), (2, 5)]"),
        ("zip", "[7]", 2, "[(7,)]"),
        ("unique", "[true, 1, 1.0, 2, 2]", 2, "[True, 2]"),
        ("flatten", "[[], [3, [4]], [], [5]]", 3, "[3, 4, 5]"),
    ],
)
def test_aliases_enforce_exact_cost_before_publication(
    tmp_path, name, args, units, expected
):
    program = IMPORT + f"""drink op = c.{name}
spillage {{ pour op({args}) }} error {{ pour "caught" }}
"""
    run_sequences(tmp_path, program, units, output=expected + "\n")
    run_sequences(tmp_path, program, units - 1, stopped=True)


def test_repeated_branches_and_empty_results(tmp_path):
    program = IMPORT + """drink child = [7, 8]
pour c.flatten([child, [], [child]])
pour [c.zip(), c.zip([], [1]), c.flatten([[[]]]), c.unique([])]
"""
    run_sequences(tmp_path, program, 4, output="[7, 8, 7, 8]\n[[], [], [], []]\n")
    run_sequences(tmp_path, program, 3, stopped=True)


def test_invalid_first_items_and_inputs_are_recoverable_at_zero(tmp_path):
    program = IMPORT + """spillage { c.zip([], 0) } error { pour "input" }
spillage { c.unique([[1]]) } error { pour "member" }
drink cycle: Any = []
push(cycle, cycle)
spillage { c.flatten(cycle) } error { pour "cycle" }
pour c.zip([], [9])
"""
    run_sequences(tmp_path, program, 0, output="input\nmember\ncycle\n[]\n")


@pytest.mark.parametrize("expr", ["c.flatten(cycle)", "c.unique([1, 1, []])"])
def test_later_error_does_not_refund_retained_items(tmp_path, expr):
    program = IMPORT + f"""drink cycle: Any = [1]
push(cycle, cycle)
spillage {{ {expr} }} error {{ pour "invalid" }}
pour [2] * 1
"""
    run_sequences(tmp_path, program, 2, output="invalid\n[2]\n")
    run_sequences(tmp_path, program, 1, output="invalid\n", stopped=True)


def test_zip_reserves_before_iteration_and_checks_cell_limit_first():
    domain = ExecutionDomain(ExecutionLimits(max_steps=1, max_total_sequence_units=0))
    try:
        with domain.enter():
            column = [0] * 1001
            with pytest.raises(ValueError, match="Zip cell limit"):
                COL["zip"](*([column] * 1000))
            assert COL["zip"]([1], []) == []
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            checkpoint_execution(step=True)
            assert domain.remaining_steps() == 0
            COL["zip"]([0])
    finally:
        domain.close()


def test_bytes_and_sets_are_leaves_and_distinct_keys():
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=4))
    try:
        members = COL["set"]([8, 9])
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            leaves = COL["flatten"]([[b"ab", members]])
            assert leaves == [b"ab", members]
            assert COL["unique"](leaves * 2) == leaves
            assert leaves[1] is members
            COL["unique"]([1])
    finally:
        domain.close()

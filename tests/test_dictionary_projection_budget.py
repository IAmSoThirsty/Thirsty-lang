"""Insertion-order dictionary snapshots share the cumulative sequence allowance."""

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


def test_dictionary_snapshot_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Dictionary snapshots\n", 1)[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, program, 10, output="['tea', 'water']\n[3, 5]\n")
    run_sequences(tmp_path, program, 9, output="['tea', 'water']\n", stopped=True)


@pytest.mark.parametrize(
    ("fn", "units", "result"),
    [
        ("keys", 2, "[3, 1]"),
        ("values", 2, "[9, 5]"),
        ("items", 6, "[(3, 9), (1, 5)]"),
    ],
)
def test_alias_and_nonstring_key_costs(tmp_path, fn, units, result):
    program = IMPORT + f"""drink data = c.dict([[3, 9], [1, 5]])
drink project = c.{fn}
spillage {{ pour project(data) }} error {{ pour "caught" }}
"""
    run_sequences(tmp_path, program, units, output=result + "\n")
    run_sequences(tmp_path, program, units - 1, stopped=True)


def test_bad_arguments_and_empty_results_at_zero(tmp_path):
    program = IMPORT + """spillage { c.items(4) } error { pour "type" }
spillage { c.dict([[1, 2], [1, 3]]) } error { pour "duplicate" }
drink blank = c.dict()
pour [c.keys(blank), c.values(blank), c.items(blank)]
"""
    run_sequences(tmp_path, program, 0, output="type\nduplicate\n[[], [], []]\n")


def test_items_keep_nested_children_but_freeze_own_structure(tmp_path):
    program = IMPORT + """drink child = [1]
drink data = {"k": child}
drink pairs = c.items(data)
data["k"] = [2]
push(child, 3)
spillage { pairs[0][1] = [9] } error { pour "immutable" }
pour pairs[0][1]
pour data["k"]
"""
    run_sequences(tmp_path, program, 3, output="immutable\n[1, 3]\n[2]\n")


@pytest.mark.parametrize("fn", ["keys", "values", "items"])
def test_reservation_precedes_projection_visits(fn):
    domain = ExecutionDomain(ExecutionLimits(max_steps=1, max_total_sequence_units=0))
    try:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            checkpoint_execution(step=True)
            assert domain.remaining_steps() == 0
            assert COL[fn]({}) == []
            COL[fn]({"k": 1})
    finally:
        domain.close()


def test_dict_charges_each_visited_pair_including_invalid_input():
    domain = ExecutionDomain(ExecutionLimits(max_steps=2, max_total_sequence_units=0))
    try:
        with domain.enter():
            assert COL["dict"]([[3, 4], [7, 9]]) == {3: 4, 7: 9}
            assert domain.remaining_steps() == 0
        with domain.enter():
            with pytest.raises(ValueError, match="key/value pairs"):
                COL["dict"]([[1, 2], [3], [4, 5]])
            assert domain.remaining_steps() == 0
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            COL["dict"]([[1, 2], [3, 4], [1, 2]])
    finally:
        domain.close()

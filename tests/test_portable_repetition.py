"""Portable checked repetition, shallow identity and allocation bounds."""

import sys

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.sequences import MAX_REPEATED_SEQUENCE_UNITS

from .test_function_effect_bounds import compile_program, run_both


def test_sequence_repetitions_on_both_hosts(tmp_path):
    source = """import "thirst::collections" as c
drink title: String = 2 * "wave"
drink items: Reservoir[Int] = [1, 2] * 2
drink original = [[1]]
drink repeated = 2 * original
repeated[0][0] = 7
repeated[0] = [9]
pour title
pour items
pour repeated[1][0]
pour original[0][0]
pour length("" * 5)
pour length(5 * [])
pour length(c.tuple([4]) * 2)
pour length(2 * c.bytes([9]))
pour length("x" * -1)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="wavewave\n[1, 2, 1, 2]\n7\n7\n0\n0\n2\n2\n0\n",
    )


@pytest.mark.parametrize(
    "source", ['"a" * 1.5', "1.5 * [1]", "[1] * [2]", 'true * "a"']
)
def test_checked_sequence_repetition_requires_int(source):
    _, errors, _ = _check_source(source)
    assert errors


def test_repeat_checks_bounds_before_returning_a_result(tmp_path):
    over_count = MAX_REPEATED_SEQUENCE_UNITS // 2 + 1
    source = f"""spillage {{ "💧" * {over_count}; pour "unexpected" }}
error {{ pour "size refused" }}
spillage {{ "x" * {sys.maxsize + 1}; pour "unexpected" }}
error {{ pour "count refused" }}
glass repeat(n: Any) {{ return "x" * n }}
spillage {{ repeat(1.5); pour "unexpected" }}
error {{ pour "type refused" }}
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="size refused\ncount refused\ntype refused\n",
    )

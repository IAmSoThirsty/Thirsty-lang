"""Checked collection addition on both ordinary hosts."""

from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    INTEGER_BIT_LIMIT_ERROR,
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch

total = STDLIB_MODULES["thirst::collections"]()["sum"]
IMPORT = 'import "thirst::collections" as c\n'


def run_sum(root, source, *, bits=4, steps=1000, units=0, output="", error=None):
    program, artifact, policy = compile_program(root, source)
    for mode, entry in (("run", program), ("run-js", artifact)):
        launch(
            root,
            mode,
            entry,
            "--policy",
            policy,
            "--authority",
            "sum-test",
            "--max-integer-bits",
            bits,
            "--max-steps",
            steps,
            "--max-total-sequence-units",
            units,
            code=1 if error else 0,
            output=output,
            error=error,
        )


def test_collection_sum_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Collection sums\n", 1)[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    # Only the second input's tuple consumes result units.
    run_sum(tmp_path, example, units=2, output="12\n3.5\n")
    run_sum(tmp_path, example, units=1, output="12\n", error=TOTAL_SEQUENCE_LIMIT_ERROR)


@pytest.mark.parametrize(
    "values",
    [
        "[15, 1]",
        "[9, 7, -1]",
        "[-15, 16]",
        "[0.5, 16]",
        "c.bytes([10, 6])",
        "c.tuple([-9, -7])",
        "c.set([6, 10])",
    ],
)
def test_oversize_input_or_intermediate_sum_is_terminal(tmp_path, values):
    run_sum(
        tmp_path,
        IMPORT + "drink accumulate = c.sum\n"
        f'spillage {{ pour accumulate({values}) }} error {{ pour "caught" }}\n'
        'pour "escaped"\n',
        units=2 if values.startswith(("c.bytes(", "c.tuple(", "c.set(")) else 0,
        error=INTEGER_BIT_LIMIT_ERROR,
    )


def test_set_construction_can_stop_before_integer_overflow(tmp_path):
    run_sum(
        tmp_path,
        IMPORT + 'spillage { pour c.sum(c.set([6, 10])) } error { pour "caught" }\n',
        units=1,
        error=TOTAL_SEQUENCE_LIMIT_ERROR,
    )


def test_every_element_consumes_a_step(tmp_path):
    run_sum(
        tmp_path,
        IMPORT + 'spillage { pour c.sum([0] * 50000) } error { pour "caught" }\n',
        bits=32,
        steps=100,
        units=50000,
        error="step limit exceeded",
    )


def test_empty_and_mixed_inputs_do_not_spend_sequence_units(tmp_path):
    run_sum(
        tmp_path,
        IMPORT + """pour c.sum([])
pour c.sum(c.bytes([5, 10]))
pour c.sum(c.set([9, 6, 6]))
pour c.sum(c.tuple([15, -15, 7]))
pour c.sum([0.5, 15, 1])
spillage { c.sum([true]) } error { pour "bad number" }
spillage { c.sum(["1"]) } error { pour "bad text" }
spillage { c.sum({"one": 1}) } error { pour "bad input" }
""",
        units=7,  # Two bytes, two distinct set members and three tuple elements.
        output="0\n15\n15\n7\n16.5\nbad number\nbad text\nbad input\n",
    )


def test_zero_width_and_exact_large_values(tmp_path):
    run_sum(
        tmp_path,
        IMPORT + "pour c.sum([0, 0.25, 0])\npour c.sum([])\n",
        bits=0,
        output="0.25\n0\n",
    )
    run_sum(
        tmp_path,
        IMPORT + "pour c.sum([9007199254740992, 1])\n",
        bits=54,
        output="9007199254740993\n",
    )


def test_reference_checks_each_visit_and_preserves_terminal_state():
    domain = ExecutionDomain(
        ExecutionLimits(max_steps=3, max_integer_bits=4, max_total_sequence_units=0)
    )
    try:
        with domain.enter():
            assert total([]) == 0 and domain.remaining_steps() == 3
            assert total([8, -7, 5]) == 6 and domain.remaining_steps() == 0
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            total([0, 0, 0, 0])
        with (
            pytest.raises(ExecutionStopped, match=INTEGER_BIT_LIMIT_ERROR),
            domain.enter(),
        ):
            total([15, 1, False])
        with domain.enter():
            with pytest.raises(TypeError, match="finite Int or Float"):
                total([False, 16])
            assert domain.remaining_steps() == 2
            assert total([15, -1]) == 14
    finally:
        domain.close()


@pytest.mark.parametrize("items", [[float("inf")], [float("nan")], [1e308, 1e308]])
def test_non_finite_numbers_are_recoverable(items):
    with pytest.raises(ValueError, match="finite"):
        total(items)

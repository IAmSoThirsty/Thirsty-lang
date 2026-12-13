"""Eager transforms snapshot their inputs and share the execution allowance."""

from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch
from .test_total_sequence_limit import run_sequences

COL = STDLIB_MODULES["thirst::collections"]()
IMPORT = 'import "thirst::collections" as c\n'


def test_transform_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Collection transforms\n", 1)[
        1
    ]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, example, 4, output="[2, 4, 6]\n[2]\n6\n")


@pytest.mark.parametrize("name", ["map", "group_by", "filter", "reduce"])
def test_callback_input_mutation_and_shallow_aliases(name):
    first, last = [1], [2]
    source = [first, last]
    seen = []

    def observe(*args):
        item = args[-1]
        seen.append(item)
        if item is first:
            source[1] = [9]
            source.append([3])
            last.append(8)
        if name == "group_by":
            return 0
        if name == "reduce":
            return args[0] + item[0]
        return item

    result = (
        COL[name](observe, source, 0)
        if name == "reduce"
        else COL[name](observe, source)
    )
    assert seen == [[1], [2, 8]] and seen[1] is last
    assert source == [[1], [9], [3]]
    if name == "reduce":
        assert result == 3
    else:
        values = result[0] if name == "group_by" else result
        assert values is not source and values[0] is first and values[1] is last


def test_portable_snapshot_order_and_mutation(tmp_path):
    source = IMPORT + """drink items = [1, 2]
glass observe(x) {
    thirsty (x == 1) { items[1] = 9; push(items, 3) }
    return x
}
glass add(a, x) { return a + observe(x) }
pour c.map(observe, items)
pour items
items[1] = 2
pour c.filter(observe, items)
items[1] = 2
pour c.group_by(observe, items)[3]
items[1] = 2
pour c.reduce(add, items, 0)
pour items
"""
    run_sequences(
        tmp_path,
        source,
        9,
        output="[1, 2]\n[1, 9, 3]\n[1, 2, 3]\n[3, 3]\n12\n[1, 9, 3, 3, 3, 3]\n",
    )


@pytest.mark.parametrize(
    ("name", "expected", "units"),
    [
        ("map", "", 1),
        ("group_by", "", 1),
        ("filter", "1\n", 0),
        ("filter", "1\n2\n", 1),
    ],
)
def test_capacity_checks_and_predicate_effects(tmp_path, name, expected, units):
    program = (
        IMPORT
        + "glass observe(x) { pour x; return x }\n"
        + (
            f'spillage {{ pour c.{name}(observe, [1,2]) }} error {{ pour "caught" }}\n'
            'pour "escaped"\n'
        )
    )
    run_sequences(tmp_path, program, units, output=expected, stopped=True)


def test_empty_rejected_and_scalar_results_are_free(tmp_path):
    program = IMPORT + """glass discard(x) { return false }
glass subtract(a,b) { return a - b }
pour c.map(discard, [])
pour c.group_by(discard, [])
pour c.filter(discard, [1,2,3])
pour c.reduce(subtract, [9, 3, 2])
pour c.reduce(subtract, [], none)
"""
    run_sequences(tmp_path, program, 0, output="[]\n{}\n[]\n4\nNone\n")


@pytest.mark.parametrize("name", ["map", "group_by"])
def test_reservation_survives_callback_failure(tmp_path, name):
    program = (
        IMPORT
        + 'glass broken(x) { throw "stop" }\n'
        + (
            f'spillage {{ c.{name}(broken, [1, 2]) }} error {{ pour "caught" }}\n'
            "pour [1] * 1\n"
        )
    )
    run_sequences(tmp_path, program, 2, output="caught\n", stopped=True)


def test_callback_uses_remaining_allowance(tmp_path):
    program = (
        IMPORT
        + "glass repeat_one(x) { return [x] * 1 }\npour c.map(repeat_one, [4, 5])\n"
    )
    run_sequences(tmp_path, program, 4, output="[[4], [5]]\n")
    run_sequences(tmp_path, program, 3, stopped=True)


@pytest.mark.parametrize("name", ["map", "group_by"])
def test_transform_does_not_expand_authority(tmp_path, name):
    program = (
        IMPORT
        + "glass emit(x) { pour x; return x }\n"
        + (
            f"glass limited() effects [] {{ return c.{name}(emit, [1]) }}\n"
            'spillage { limited() } error { pour "caught" }\n'
        )
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        output="",
        error="declared bound",
    )


@pytest.mark.parametrize("name", ["map", "filter", "group_by", "reduce"])
def test_step_exhaustion_precedes_any_callback(tmp_path, name):
    program = (
        IMPORT
        + "glass emit(x, y = 0) { pour x; return x }\n"
        + (f'spillage {{ c.{name}(emit, [0] * 1000) }} error {{ pour "caught" }}\n')
    )
    source, artifact, policy = compile_program(tmp_path, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "transform-test",
            "--max-steps",
            "100",
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_reference_exact_step_and_result_boundaries():
    domain = ExecutionDomain(ExecutionLimits(max_steps=6, max_total_sequence_units=3))
    try:
        with domain.enter():
            assert COL["map"](abs, [-1, 0, 1]) == [1, 0, 1]
            assert domain.remaining_steps() == 0
        with domain.enter():
            assert COL["filter"](bool, [0, 1, 0]) == [1]
            assert domain.remaining_steps() == 0
            charge_sequence_result(2)
        with domain.enter():
            assert COL["reduce"](max, [3, 2, 1]) == 3
            assert domain.remaining_steps() == 1
            charge_sequence_result(3)
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            for name in ("map", "filter", "reduce", "group_by"):
                with pytest.raises(TypeError, match="callable"):
                    COL[name](1, [1, 2, 3])
            assert COL["map"](abs, [1, 2, 3]) == [1, 2, 3]
            charge_sequence_result(1)
    finally:
        domain.close()

"""Native sequence relations, exact traversal budgets and terminal denial."""

import itertools
import json
import operator
import shutil
import subprocess
from pathlib import Path

import pytest

from utf.thirsty_lang import cli, js_host
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.sequence_comparison import MAX_COMPARISON_DEPTH, compare_values

from .test_function_effect_bounds import compile_program, run_both
from .test_integer_arithmetic_limits import run_hosts

_RELATIONS = [
    operator.eq,
    operator.ne,
    operator.lt,
    operator.le,
    operator.gt,
    operator.ge,
]


def test_guide_comparisons(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Comparing nested sequences\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_both(
        tmp_path,
        *compile_program(tmp_path, example),
        output="True\n[[1, 4], [2]]\nFalse\n",
    )


def test_cross_host_immutable_order_and_tie(tmp_path):
    program = """import "thirst::collections" as c
drink a = c.tuple([[1, 2], [3]])
drink b = c.tuple([[1, 2], [4]])
drink x = c.bytes([1, 2])
drink y = c.bytes([1, 2, 3])
pour [a < b, a <= b, a > b, a >= b, a == b, a != b]
pour [x == y, x < y, [x] <= [y], min(y, x) == x, max(a, b) == b]
pour [[true, false] == [1, 0], [[true], 2] < [[1], 3]]
pour [["🌊"] > ["Ｚ"], ["café"] != ["cafe"]]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="[True, True, False, False, False, True]\n[False, True, True, True, True]\n[True, True]\n[True, True]\n",
    )


def _pairs():
    for values in (
        [[], [0], [False], [True], [0, 1], [0, 1, 2], [1.0], [1, 0], [2**60]],
        [[[]], [[0]], [[False]], [[1], [2]], [[1], [3]], [[1, 2]]],
        [[""], ["🌊"], ["Ｚ"], ["a"], ["ae"], ["a", "é"]],
    ):
        yield from itertools.product(values, repeat=2)


def test_native_relations_and_exact_steps():
    for left, right in _pairs():
        for relation in _RELATIONS:
            assert compare_values(left, right, relation) is relation(left, right)
    domain = ExecutionDomain(ExecutionLimits(max_steps=8, max_total_sequence_units=0))
    try:
        for a, b, op, cost in (
            ([1], [1, 2], operator.eq, 0),
            ([1], [1, 2], operator.lt, 1),
            ([0] * 400, [1] * 400, operator.lt, 1),
            (([1, 2], 3), ([1, 2], 4), operator.lt, 4),
            (bytes([2, 4]), bytes([2, 3]), operator.gt, 2),
            ([["🌊" * 257]], [["🌊" * 257]], operator.eq, 4),
        ):
            with domain.enter():
                assert compare_values(a, b, op) is op(a, b)
                assert domain.remaining_steps() == 8 - cost
        first, equal = [1], [1]
        with domain.enter():
            assert BUILTINS["min"](first, equal, first) is first
            assert domain.remaining_steps() == 5
    finally:
        domain.close()


def test_governed_node_differential_and_exact_steps(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for sequence comparison checks")
    pairs = [[a, b, [op(a, b) for op in _RELATIONS]] for a, b in _pairs()]
    source = (
        cli._JS_GOVERNED_PRIMITIVES
        + js_host._NODE_HOST
        + js_host.NODE_STDLIB
        + "\nconst pairs = "
        + json.dumps(pairs, ensure_ascii=False)
        + ";\n"
        + """
const assert = require('node:assert/strict');
const ops = ['==','!=','<','<=','>','>='];
const initial = __sequenceUnitsLeft;
for (const [x,y,answers] of pairs) {
  for (const [index,op] of ops.entries()) assert.equal(__binary(op,x,y),answers[index]);
}
for (const [x,y,op,cost] of [
  [[1n],[1n,2n],'==',0n], [[1n],[1n,2n],'<',1n],
  [Array(400).fill(0n),Array(400).fill(1n),'<',1n],
  [__immutable('tuple',[[1n,2n],3n]),__immutable('tuple',[[1n,2n],4n]),'<',4n],
  [__immutable('bytes',[2n,4n]),__immutable('bytes',[2n,3n]),'>',2n],
  [[['🌊'.repeat(257)]],[['🌊'.repeat(257)]],'==',4n]
]) {
  const before = __steps;
  assert.equal(__binary(op,x,y),cost !== 0n);
  assert.equal(__steps - before,cost);
}
const first = [1n], equal = [1n];
const before = __steps;
assert.equal(__minimum(first,equal,first),first);
assert.equal(__steps-before,3n);
let a = 1n, b = 1n;
for (let n=0;n<64;n++) { a=[a]; b=[b]; }
assert.equal(__binary('==',a,b),true);
assert.throws(() => __binary('==',[a],[b]), /nesting limit/);
const c = [], d = [];
c.push(c);
d.push(d);
assert.equal(__binary('==',c,c),true);
assert.throws(() => __binary('<',c,d), /nesting limit/);
assert.equal(__binary('<',[0n,c],[1n,d]),true);
assert.equal(__sequenceUnitsLeft,initial);
"""
    )
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        cwd=tmp_path,
        input=source,
        capture_output=True,
        encoding="utf8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_depth_boundary_and_cycle_identity():
    assert MAX_COMPARISON_DEPTH == 64
    a, b = 1, 1
    for _ in range(MAX_COMPARISON_DEPTH):
        a, b = [a], [b]
    assert compare_values(a, b, operator.eq)
    with pytest.raises(ValueError, match="nesting limit"):
        compare_values([a], [b], operator.eq)
    left, right = [], []
    left.append(left)
    right.append(right)
    for op in _RELATIONS:
        assert compare_values(left, left, op) is op(0, 0)
        with pytest.raises(ValueError, match="nesting limit"):
            compare_values(left, right, op)
    assert compare_values([0, left], [1, right], operator.lt)
    assert not compare_values([left], [right, 1], operator.eq)


@pytest.mark.parametrize(
    "expression",
    [
        "[a] == [b]",
        "[[a]] < [[b]]",
        "min([a], [b])[0][0]",
        "[0] * 60000 == [0] * 60000",
        "[0] * 60000 <= [0] * 60000",
    ],
)
def test_step_exhaustion_is_terminal_inside_guest_recovery(tmp_path, expression):
    run_hosts(
        tmp_path,
        'drink a = "a" * 60000\ndrink b = a + "z"\n'
        f'spillage {{ pour {expression} }} error {{ pour "caught" }}\npour "escaped"\n',
        "--max-steps",
        "100",
        code=1,
        output="",
        error="step limit exceeded",
    )


def test_exact_boundary_and_unvisited_tails(tmp_path):
    domain = ExecutionDomain(ExecutionLimits(max_steps=1))
    try:
        with domain.enter():
            assert compare_values([0, 1], [1, 1], operator.lt)
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            compare_values([0, 1], [0, 2], operator.lt)
    finally:
        domain.close()
    run_hosts(
        tmp_path,
        'drink a = "a" * 60000\ndrink b = a + "z"\n'
        'pour [a] < ["b"]\npour [0, a] < [1, b]\npour [a] == [b, b]\n',
        "--max-steps",
        "100",
        output="True\nTrue\nFalse\n",
    )

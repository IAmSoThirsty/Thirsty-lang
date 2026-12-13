"""Stable collection ordering and resource limits on the ordinary hosts."""

import shutil
import subprocess
from pathlib import Path

import pytest

from utf.thirsty_lang import cli, js_host
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch

sort = STDLIB_MODULES["thirst::collections"]()["sort"]
IMPORT = 'import "thirst::collections" as c\n'


def test_sort_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Stable sorting\n", 1)[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_both(
        tmp_path,
        *compile_program(tmp_path, example),
        output="[[2, 7], [2, 9], [1, 4]]\n[[2, 7], [1, 4], [2, 9]]\n",
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_stable_identity_and_key_order(reverse):
    for count in range(68):
        items = [[(i * 37 + i * i) % 7, i] for i in range(count)]
        seen = []

        def key(row, seen=seen):
            seen.append(row)
            return row[0]

        result = sort(items, reverse, key)
        expected = sorted(items, reverse=reverse, key=lambda row: row[0])
        assert result is not items and seen == items
        assert all(a is b for a, b in zip(result, expected, strict=True))
        assert sort(items, reverse) == sorted(items, reverse=reverse)


def test_reference_costs_and_terminal_stop():
    text = "🌊" * 257
    domain = ExecutionDomain(ExecutionLimits(max_steps=12, max_total_sequence_units=3))
    try:
        for values, steps in [
            ([], 0),
            ([1], 1),
            ([2, 1], 5),
            ([1, 2, 3], 12),
            ([text, text], 7),
            ([[text], [text]], 8),
            ([True, 1], 5),
        ]:
            with domain.enter():
                assert sort(values) == sorted(values)
                assert domain.remaining_steps() == 12 - steps
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            sort([1, 2, 3], False, lambda x: x)
        with domain.enter():
            with pytest.raises(TypeError, match="Bool"):
                sort([1, 2, 3], 1)
            with pytest.raises(TypeError, match="callable"):
                sort([1, 2, 3], False, 0)
            assert sort([1, 2, 3]) == [1, 2, 3]
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            with pytest.raises(ValueError, match="bad key"):
                sort([1, 2, 3], False, lambda x: int("bad key"))
            sort([1])
    finally:
        domain.close()


def test_node_costs_and_order(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for executable sort checks")
    probe = """
const assert = require('node:assert/strict');
const text = '🌊'.repeat(257);
for (const [source,steps] of [
 [[],0n], [[1n],1n], [[2n,1n],5n], [[1n,2n,3n],12n], [[text,text],7n],
 [[[text],[text]],8n], [[true,1n],5n]
]) {
  const before = __steps, units = __sequenceUnitsLeft;
  const result = __stableSort(source);
  assert.notEqual(source,result);
  assert.equal(__steps-before,steps);
  assert.equal(units-__sequenceUnitsLeft,BigInt(source.length));
}
for (let n=0;n<=67;n++) {
  const values=Array.from({length:n},(_,i)=>BigInt((i*37+i*i)%7));
  for (const reverse of [false,true]) {
    const expected=values.slice().sort((a,b)=>Number(reverse ? b-a : a-b));
    assert.deepEqual(__stableSort(values,reverse),expected);
  }
}
"""
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        input=cli._JS_GOVERNED_PRIMITIVES
        + js_host._NODE_HOST
        + js_host.NODE_STDLIB
        + probe,
        capture_output=True,
        cwd=tmp_path,
        encoding="utf8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_portable_collections_and_snapshot(tmp_path):
    source = IMPORT + """drink values = [3, 1, 2]
glass observe(v) { pour v; push(values, 0); return v }
pour c.sort(values, false, observe)
pour values
pour c.sort([7], true, observe)
pour c.sort(c.tuple([3, 1, 3]))
pour c.sort(c.bytes([3, 1, 2]), true)
pour c.sort(c.set([2, 1, 3, 1]))
pour c.sort([true, 1, false, 0], true)
pour c.sort(["🌊", "Ｚ", "A"])[0]
pour c.sort([9007199254740993, 9007199254740992.0])[1]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="3\n1\n2\n[1, 2, 3]\n[3, 1, 2, 0, 0, 0]\n7\n[7]\n[1, 3, 3]\n[3, 2, 1]\n[1, 2, 3]\n[True, 1, False, 0]\nA\n9007199254740993\n",
    )


def test_key_cannot_bypass_policy(tmp_path):
    program = (
        IMPORT + "glass score(x) { pour x; return x }\nc.sort([2, 1], false, score)\n"
    )
    policy = 'when action == "import" and target == "thirst::collections" => ALLOW\nwhen true => DENY\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, policy),
        code=2,
        output="",
        error="denied",
    )


@pytest.mark.parametrize(
    ("program", "flag", "limit", "error"),
    [
        ("c.sort([0] * 60000)", "--max-steps", 100, "step limit exceeded"),
        (
            'c.sort(["a" * 60000, "a" * 60000])',
            "--max-steps",
            100,
            "step limit exceeded",
        ),
        (
            "c.sort([[0] * 60000, [0] * 60000])",
            "--max-steps",
            100,
            "step limit exceeded",
        ),
        (
            "c.sort([2,1], false, score)",
            "--max-total-sequence-units",
            0,
            TOTAL_SEQUENCE_LIMIT_ERROR,
        ),
        (
            "c.sort([1] * 2, false, score)",
            "--max-total-sequence-units",
            3,
            TOTAL_SEQUENCE_LIMIT_ERROR,
        ),
        ("c.sort([])", "--max-total-sequence-units", 0, None),
        ("c.sort([2,1])", "--max-total-sequence-units", 2, None),
    ],
)
def test_limits_before_callback_and_during_comparison(
    tmp_path, program, flag, limit, error
):
    text = (
        IMPORT
        + "glass score(x) { pour x; return x }\nspillage { pour "
        + program
        + ' } error { pour "caught" }\n'
    )
    source, artifact, policy = compile_program(tmp_path, text)
    for mode, entry in [("run", source), ("run-js", artifact)]:
        launch(
            tmp_path,
            mode,
            entry,
            "--policy",
            policy,
            "--authority",
            "sort-test",
            flag,
            str(limit),
            code=1 if error else 0,
            output="" if error else "[]\n" if limit == 0 else "[1, 2]\n",
            error=error,
        )

"""Budget every visited membership candidate and preserve generator control."""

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

from .test_function_effect_bounds import compile_program, run_both
from .test_integer_arithmetic_limits import run_hosts


def test_membership_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "#### Comparing membership candidates\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_both(tmp_path, *compile_program(tmp_path, example), output="True\nFalse\n")


def test_reference_visits_and_comparisons_have_distinct_charges():
    domain = ExecutionDomain(ExecutionLimits(max_steps=8, max_total_sequence_units=0))
    text = "🌊" * 257
    item = [text]
    try:
        for source, needle, found, steps in [
            ([text], text, True, 3),
            ([item], item, True, 1),
            ([item], [text], True, 4),
            (([text],), [text + "a"], False, 4),
            ([["a", text]], ["b", text], False, 3),
            (["x", text], "x", True, 2),
            ([True], 1, True, 1),
            ([1.0], True, True, 1),
            ([bytes([1, 2])], bytes([1, 3]), False, 3),
            ([], text, False, 0),
        ]:
            with domain.enter():
                assert BUILTINS["contains"](source, needle) is found
                assert domain.remaining_steps() == 8 - steps
    finally:
        domain.close()


def test_governed_node_exact_search_costs(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for executable membership checks")
    probe = """
const assert = require('node:assert/strict');
const text = '🌊'.repeat(257), item = [text];
const initial = __sequenceUnitsLeft;
for (const [source,needle,found,steps] of [
  [[text],text,true,3n], [[item],item,true,1n], [[item],[text],true,4n],
  [__immutable('tuple',[[text]]),[text+'a'],false,4n],
  [[['a',text]],['b',text],false,3n], [['x',text],'x',true,2n],
  [[true],1n,true,1n], [[1],true,true,1n],
  [[__immutable('bytes',[1n,2n])],__immutable('bytes',[1n,3n]),false,3n],
  [[],text,false,0n]
]) {
  const before = __steps;
  assert.equal(__contains(source,needle),found);
  assert.equal(__steps-before,steps);
}
const x = [], y = [];
x.push(x);
y.push(y);
assert.throws(() => __contains([x],y),/nesting limit/);
assert.equal(__contains([x],x),true);
assert.equal(__sequenceUnitsLeft,initial);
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


def test_stop_after_exact_scan_and_cycles():
    domain = ExecutionDomain(ExecutionLimits(max_steps=2))
    try:
        with domain.enter():
            assert BUILTINS["contains"](["a" * 256], "a" * 256)
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            BUILTINS["contains"](["a" * 257], "a" * 257)
    finally:
        domain.close()
    a, b = [], []
    a.append(a)
    b.append(b)
    assert BUILTINS["contains"]([a], a)
    with pytest.raises(ValueError, match="nesting limit"):
        BUILTINS["contains"]([a], b)


@pytest.mark.parametrize(
    "expression",
    [
        "contains([a], b)",
        "search([[a]], [b])",
        "contains([[0] * 60000], [0] * 60000)",
        "contains(rows(), b)",
    ],
)
def test_terminal_exhaustion_during_candidate_checks(tmp_path, expression):
    run_hosts(
        tmp_path,
        'drink a = "a" * 60000\ndrink b = a + "b"\ndrink search = contains\n'
        "glass* rows() -> Unfold[String] {\n"
        '    cleanup { yield a; pour "resumed" } finally { pour "disposed" }\n'
        "}\n"
        f'spillage {{ pour {expression} }} error {{ pour "caught" }}\npour "escaped"\n',
        "--max-steps",
        "100",
        code=1,
        output="",
        error="step limit exceeded",
    )


def test_first_match_preserves_closure_and_nested_boolean_equality(tmp_path):
    run_hosts(
        tmp_path,
        'drink text = "a" * 60000\n'
        "glass* rows() -> Unfold[String] {\n"
        '    cleanup { yield "x"; yield text } finally { pour "closed" }\n'
        "}\n"
        'pour contains(rows(), "x")\n'
        'pour [contains([true], 1), contains([[false]], [0]), contains(["x", text], "x")]\n',
        "--max-steps",
        "100",
        output="closed\nTrue\n[True, True, True]\n",
    )

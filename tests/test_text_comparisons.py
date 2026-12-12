"""Scalar text ordering and bounded work in ordinary Thirsty-Lang hosts."""

import hashlib
import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from utf.thirsty_lang import cli, js_host
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.text_tools import compare_text

from .test_function_effect_bounds import compile_program, run_both
from .test_integer_arithmetic_limits import run_hosts
from .test_js_source_modules import launch, write


def test_example_from_development_guide(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Comparing strings\n", 1)[1]
    source = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="True\nFalse\nalpha\n"
    )


def _examples():
    texts = ["", "\0", "a", "aa", "a\0", "aZ", "A", "e\u0301", "é", "Ｚ", "🌊", "🌊𐐷"]
    yield from itertools.product(texts, repeat=2)
    for n in (1, 254, 255, 256, 257, 511, 512, 513):
        for symbol in ("a", "🌊"):
            stem = symbol * n
            yield stem, stem
            yield stem, stem + "x"
            yield stem + "🌊", stem + "Ｚ"
            yield stem + "Ｚ", stem + "🌊"
            yield "a" + stem, "b" + stem


def _cost(a, b):
    pairs = 0
    for x, y in zip(a, b, strict=False):
        pairs += 1
        if x != y:
            break
    return (pairs + 255) // 256


def test_reference_ordering_exact_step_cost_and_zero_result_budget():
    domain = ExecutionDomain(ExecutionLimits(max_steps=8, max_total_sequence_units=0))
    try:
        for left, right in _examples():
            cost = _cost(left, right)
            with domain.enter():
                assert compare_text(left, right) == (left > right) - (left < right)
                assert domain.remaining_steps() == 8 - cost
            for name, select in (("min", min), ("max", max)):
                with domain.enter():
                    assert BUILTINS[name](left, right) is select(left, right)
                    assert domain.remaining_steps() == 7 - cost
    finally:
        domain.close()


def test_insufficient_step_limit_blocks_selection():
    domain = ExecutionDomain(ExecutionLimits(max_steps=2))
    try:
        with domain.enter():
            assert BUILTINS["min"]("🌊" * 256, "🌊" * 257) == "🌊" * 256
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            BUILTINS["max"]("🌊" * 257, "🌊" * 257)
    finally:
        domain.close()


def test_governed_node_text_differential(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for executable comparison checks")
    pairs = [
        [a, b, _cost(a, b), [a == b, a != b, a < b, a <= b, a > b, a >= b]]
        for a, b in _examples()
    ]
    script = (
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
for (const [a,b,cost,answers] of pairs) {
  for (const [k,op] of ops.entries()) {
    const before = __steps;
    assert.equal(__binary(op,a,b), answers[k]);
    assert.equal(__steps-before, BigInt(cost));
  }
  const before = __steps;
  assert.equal(__minimum(a,b), answers[3] ? a : b);
  assert.equal(__maximum(a,b), answers[5] ? a : b);
  assert.equal(__steps-before, 2n * BigInt(1 + cost));
}
assert.equal(__sequenceUnitsLeft, initial);
"""
    )
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        input=script,
        cwd=tmp_path,
        capture_output=True,
        encoding="utf8",
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "expression",
    [
        "a == b",
        "a != b",
        "a < b",
        "a <= b",
        "a > b",
        "a >= b",
        "min(a, b)[0]",
        "choose(a, b)[0]",
    ],
)
def test_stop_is_terminal_during_a_long_common_prefix(tmp_path, expression):
    run_hosts(
        tmp_path,
        'drink a = "a" * 60000\ndrink b = a + "z"\ndrink choose = max\n'
        f'spillage {{ pour {expression} }} error {{ pour "caught" }}\npour "escaped"\n',
        "--max-steps",
        "100",
        code=1,
        output="",
        error="step limit exceeded",
    )


def test_long_unexamined_suffix_and_ordinary_operators(tmp_path):
    run_hosts(
        tmp_path,
        'drink a = "🌊" * 60000\n'
        'pour ["a" < a, "🌊" <= a, a > "Ｚ", "é" != "é", a != "", min(a, "x")]\n'
        'pour "a" + "b" * 2\n',
        "--max-steps",
        "100",
        output="[True, True, True, True, True, 'x']\nabb\n",
    )


def test_standalone_compilation_and_frozen_shield_primitives(tmp_path):
    # Normalize only the platform index constant to compare with the 64-bit baseline.
    baseline = cli._JS_SHIELD_PRIMITIVES.replace(
        f"const __repeatIndexMax = {sys.maxsize}n;",
        "const __repeatIndexMax = 9223372036854775807n;",
    )
    assert hashlib.sha256(baseline.encode()).hexdigest() == (
        "386767ae8796552c67e08645b4163c73e163ea97d27d86b442d5c0e197105b6e"
    )
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for standalone comparison execution")
    source = write(
        tmp_path / "compare.thirsty",
        'drink greater = "🌊" > "Ｚ"\ndrink equal = "é" == "é"\n',
    )
    launch(tmp_path, "build", source, "--allow-governance-loss")
    standalone = source.with_suffix(".js")
    for code in (standalone.read_text(encoding="utf8"), cli._JS_GOVERNED_PRIMITIVES):
        assert "Array.from(a, ch => ch.codePointAt(0))" not in code
        assert "/*__TEXT_" not in code
    # Standalone builds permit pure expressions but no governed output.
    assertions = (
        "\nconst assert = require('node:assert/strict');\n"
        f"assert.equal({cli._js_name('greater')}, true);\n"
        f"assert.equal({cli._js_name('equal')}, false);\n"
    )
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        input=standalone.read_text(encoding="utf8") + assertions,
        cwd=tmp_path,
        capture_output=True,
        encoding="utf8",
        timeout=30,
    )
    assert (result.returncode, result.stdout) == (0, ""), result.stderr

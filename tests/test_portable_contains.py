"""Portable membership on native, lazy and governed guest values."""

import json
from itertools import product
from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.js_stdlib import RANGE_RUNTIME
from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.range_value import RangeValue

from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_generator_cleanup import DENY_ENV, ENV
from .test_governed_js_host import run_node_probe
from .test_integer_ranges import ALLOW, IMPORT
from .test_js_source_modules import launch


def test_documented_membership(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Membership with contains\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    formatted = format_program(parse(example))
    assert format_program(parse(formatted)) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted),
        output="True\nFalse\nTrue\nTrue\nTrue\n",
    )


def test_interval_membership_matches_materialized_small_ranges(tmp_path):
    cases = []
    for start, stop, stride in product((-9, 0, 4, 11), (-7, 0, 5, 10), (-4, -1, 1, 3)):
        items = list(range(start, stop, stride))
        view = RangeValue(start, stop, stride)
        for key in [*range(-11, 13), True, False, 0.5, "1", None]:
            expected = key in items
            assert BUILTINS["contains"](view, key) is expected
            cases.append([start, stop, stride, key, expected])
    run_node_probe(
        tmp_path,
        RANGE_RUNTIME + "const cases = " + json.dumps(cases) + ";\n" + r"""
const assert = require('node:assert/strict');
for (const [a, b, step, key, expected] of cases) {
  const view = __makeRange(BigInt(a), BigInt(b), BigInt(step));
  assert.equal(__contains(view, key), expected);
  if (Number.isInteger(key)) assert.equal(__contains(view, BigInt(key)), expected);
}
""",
    )


def test_large_range_membership_in_small_step_budget(tmp_path):
    last = 10**100
    text = IMPORT + f"""drink r = ranges.between(0, {last + 1}, 5)
drink rev = r[::-1]
pour [contains(r, {last}), contains(r, {last - 1}), contains(rev, 0)]
pour [contains(rev, {last + 5}), contains(rev, -5), contains(r[::2], 5)]
pour [contains(r, false), contains(r, 5.0), contains(r, 0.5), contains(r, "0")]
"""
    source, artifact, policy = compile_program(tmp_path, text, ALLOW)
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            150,
            output="[True, False, True]\n[False, False, False]\n[True, True, False, False]\n",
        )


def test_structural_membership_and_invalid_operands(tmp_path):
    text = """import "thirst::collections" as c
drink raw = c.bytes([0, 1, 255, 0])
drink key = c.tuple([1, 2])
drink rights = c.set([key])
drink index = {"label": 2}
pour [contains([[1]], [true]), contains(key, 2.0), contains(rights, c.tuple([true, 2]))]
pour [contains(index, "label"), contains(index, 2), contains("A🌊B", "🌊B"), contains("", "")]
pour [contains(raw, 255), contains(raw, true), contains(raw, c.bytes([])), contains(raw, c.bytes([255, 1]))]
glass checked(haystack, needle) {
    spillage { pour contains(haystack, needle) } error { pour "invalid" }
}
checked(raw, -1)
checked(raw, 256)
checked(raw, 1.0)
checked("text", 1)
checked(1, 2)
checked(index, [1])
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output=(
            "[True, True, True]\n[True, False, True, True]\n[True, True, True, False]\n"
            + "invalid\n" * 6
        ),
    )


def test_early_success_closes_producer_and_exhaustion_finishes_it(tmp_path):
    text = """glass* entries() -> Unfold[Int] {
    cleanup { yield 1; yield 2; pour "resumed" } finally { pour "closed" }
}
fountain Values implements Iterable {
    glass* iterate(self) -> Unfold[Int] {
        cleanup { yield 3; pour "unexpected" } finally { pour "disposed" }
    }
}
pour contains(entries(), 1)
pour contains(entries(), 4)
pour contains(new Values(), 3)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="closed\nTrue\nresumed\nclosed\nFalse\ndisposed\nTrue\n",
    )


def test_closing_denial_stays_terminal(tmp_path):
    text = ENV + """glass* entries() -> Unfold[Int] {
    cleanup { yield 1; pour "resumed" } finally { env.get("THIRSTY_TEST_CLEANUP") }
}
spillage { pour contains(entries(), 1) } error { pour "caught" }
pour "continued"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text, DENY_ENV),
        code=2,
        output="",
        error="governance denied",
    )


def test_stop_abandons_producer_without_cleanup_or_recovery(tmp_path):
    text = """glass* forever() -> Unfold[Int] {
    cleanup { refill (true) { yield 1 } } finally { pour "cleanup" }
}
spillage { pour contains(forever(), 2) } error { pour "caught" }
"""
    source, artifact, policy = compile_program(tmp_path, text)
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            100,
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_search_metering_counts_scalar_chunks_and_examined_entries(tmp_path):
    domain = ExecutionDomain(ExecutionLimits(max_steps=2))
    try:
        for value, item, expected in [
            ("🌊" * 256, "🌊", True),
            (bytes(512), 0, True),
            ([1, 2, 3], 2, True),
        ]:
            with domain.enter():
                assert BUILTINS["contains"](value, item) is expected
        for value, item in [("🌊" * 257, "🌊"), (bytes(257), bytes(1)), ([1, 2, 3], 3)]:
            with (
                pytest.raises(ExecutionStopped, match="step limit exceeded"),
                domain.enter(),
            ):
                BUILTINS["contains"](value, item)
    finally:
        domain.close()
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const raw = __immutable('bytes', Array(257).fill(0n));
const one = __immutable('bytes', [0n]);
function cost(value, key, expected) {
  const before = __steps;
  assert.equal(__contains(value, key), true);
  assert.equal(__steps - before, BigInt(expected));
}
cost('🌊'.repeat(256), '🌊', 2);
cost('🌊'.repeat(257), '🌊', 3);
cost(raw, 0n, 2);
cost(raw, one, 3);
cost([1n, 2n, 3n], 2n, 2);
""",
    )

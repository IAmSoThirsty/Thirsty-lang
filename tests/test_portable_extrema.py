"""Exact selection, magnitude and execution limits on both governed hosts."""

import math
from pathlib import Path

import pytest

from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.decimal_value import parse as decimal
from utf.thirsty_lang.execution import (
    INTEGER_BIT_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.invocation_instructions import CallInstruction
from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.typesys import FloatType, IntType, ValueChoiceType

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_integer_arithmetic_limits import run_hosts


def test_guide_example_and_stdout_denial(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "## Absolute value and ordered selection\n", 1
    )[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    formatted = format_program(parse(program))
    assert format_program(parse(formatted)) == formatted
    run_both(
        tmp_path, *compile_program(tmp_path, formatted), output="17\n17\n0.75\n1.0\n"
    )
    denied = tmp_path / "denied"
    run_both(
        denied,
        *compile_program(denied, program, "when true => DENY\n"),
        code=2,
        output="",
        error="denied",
    )


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("pour abs()", "E030"),
        ("pour abs(1, 2)", "E030"),
        ("pour min()", "E030"),
        ("pour max()", "E030"),
        ("pour abs(x: 1)", "E901"),
        ("pour min(2, y: 1)", "E901"),
        ("pour max(false, true)", "E901"),
        ("pour abs(true)", "E901"),
        ('pour abs("abc")', "E901"),
        ("pour min(1, none)", "E901"),
        ('pour max(1, dynamic, "x")', "E901"),
        ('pour min({"a": 1}, {"b": 2})', "E901"),
        ("drink r: Int = abs(0.5)", "E021"),
        ("drink n: String = max(1, 2)", "E021"),
        ("drink n: Int = min(1, 2.0)", "E021"),
        ("drink n: Int = min([3, 2])", "E021"),
    ],
)
def test_direct_diagnostics(text, code):
    assert code in [e.code for e in check("drink dynamic: Any = 1\n" + text)]


def test_selection_types_argument_span_and_shadowing():
    assert [(e.code, e.span) for e in check("pour abs(true)")] == [
        ("E901", (1, 10, 1, 14))
    ]
    assert [e.code for e in check("pour min(missing, absent)")] == ["E011", "E011"]
    assert not check("glass custom(abs, min, max) { return abs(min(), max()) }")
    module = check_module_ir(parse("drink a = abs(2)\ndrink b = max(1, 1.0)\n"))
    magnitude, selection = (
        module.invocation_instruction(stmt.init_expr, CallInstruction)
        for stmt in module.program.stmts
    )
    assert isinstance(magnitude.result_type, IntType)
    assert isinstance(selection.result_type, ValueChoiceType)
    assert {type(t) for t in selection.result_type.alternatives} == {IntType, FloatType}


def test_huge_mixed_ties_aliases_and_signed_zero(tmp_path):
    text = """drink least = min
drink greatest = max
drink magnitude = abs
glass clamp(x: Int) -> Int effects [] { return min(10, max(0, x)) }
glass custom(abs) { return abs(4, 9) }
pour [least(1.0, 1), greatest(1, 1.0), magnitude(-0.0)]
pour max(9007199254740992.0, 9007199254740993)
pour min(9007199254740993, 9007199254740992.0)
pour [clamp(-3), clamp(7), clamp(20), custom(greatest)]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="[1.0, 1, 0.0]\n9007199254740993\n9007199254740992.0\n[0, 7, 10, 9]\n",
    )


def test_exact_decimal_and_unicode_order(tmp_path):
    text = """import "thirst::decimal" as d
drink a: Decimal = d.parse("-9007199254740993.00000001")
drink b: Decimal = d.parse("9007199254740993.00000002")
drink magnitude: Decimal = abs(a)
pour min(magnitude, b)
pour max(magnitude, b)
pour min("🌊", "Ｚ")
pour max("a", "aa", "ab")
spillage { min(a, d.from_int(5), unknown()) } error { pour "mixed" }
glass unknown() -> Any { return 5 }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="9007199254740993.00000001\n9007199254740993.00000002\nＺ\nab\nmixed\n",
    )


def test_sequences_keep_the_first_alias_and_evaluate_once(tmp_path):
    text = """import "thirst::collections" as c
drink events: Reservoir[Int] = []
glass mark(x: Int) -> Int { push(events, x); return x }
drink a: Reservoir[Int] = [4, 2]
drink b: Reservoir[Int] = [4, 2]
push(max(a, b), 9)
pour [a, b, min(b)]
pour min(mark(3), mark(1), mark(2))
pour events
pour c.to_list(min(c.tuple([2, 3]), c.tuple([2])))
pour c.to_list(max(c.bytes([2, 3]), c.bytes([2, 5])))
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="[[4, 2, 9], [4, 2], [4, 2]]\n1\n[3, 1, 2]\n[2]\n[2, 5]\n",
    )


def test_invalid_aliases_and_dynamic_operands(tmp_path):
    text = """drink least = min
drink greatest = max
drink magnitude = abs
drink flag: Any = true
drink seen: Reservoir[Int] = []
spillage { magnitude() } error { push(seen, 1) }
spillage { magnitude(1, 2) } error { push(seen, 2) }
spillage { least() } error { push(seen, 3) }
spillage { greatest() } error { push(seen, 4) }
spillage { abs(flag) } error { push(seen, 5) }
spillage { least(0, true) } error { push(seen, 6) }
spillage { greatest("x", 0) } error { push(seen, 7) }
spillage { max(flag, 1) } error { push(seen, 8) }
pour seen
pour min(false)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="[1, 2, 3, 4, 5, 6, 7, 8]\nFalse\n",
    )


@pytest.mark.parametrize("expr", ["abs(256)", "magnitude(256)"])
def test_width_limit_is_terminal_for_positive_operands(tmp_path, expr):
    run_hosts(
        tmp_path,
        f'drink magnitude = abs\nspillage {{ pour {expr} }} error {{ pour "caught" }}\npour "escaped"\n',
        "--max-integer-bits",
        "8",
        code=1,
        output="",
        error=INTEGER_BIT_LIMIT_ERROR,
    )


def test_width_boundary_and_nonarithmetic_selection(tmp_path):
    run_hosts(
        tmp_path,
        "pour [abs(-255), abs(255), abs(0), min(256, 257), max(256, 257)]\n",
        "--max-integer-bits",
        "8",
        output="[255, 255, 0, 256, 257]\n",
    )


def test_budget_identity_and_zero(tmp_path):
    domain = ExecutionDomain(ExecutionLimits(max_steps=2, max_integer_bits=0))
    first, second = [1], [1]
    try:
        for name in ("min", "max"):
            with domain.enter():
                assert BUILTINS[name](first, second) is first
                assert domain.remaining_steps() == 0
            with domain.enter():
                assert BUILTINS[name](first, first, first) is first
                assert domain.remaining_steps() == 0
            with (
                pytest.raises(ExecutionStopped, match="step limit exceeded"),
                domain.enter(),
            ):
                BUILTINS[name](1, 2, 3, 4)
        with domain.enter():
            assert BUILTINS["abs"](0) == 0
            assert math.copysign(1, BUILTINS["abs"](-0.0)) == 1
            assert BUILTINS["abs"](decimal("-0.001")) == decimal("0.001")
        for n in (1, -1):
            with (
                pytest.raises(ExecutionStopped, match=INTEGER_BIT_LIMIT_ERROR),
                domain.enter(),
            ):
                BUILTINS["abs"](n)
    finally:
        domain.close()
    run_node_probe(
        tmp_path,
        """
const assert = require('node:assert/strict');
const first = [1n], second = [1n];
for (const select of [__minimum, __maximum]) {
  const before = __steps;
  assert.equal(select(first), first);
  assert.equal(__steps, before);
  assert.equal(select(first, first, first), first);
  assert.equal(__steps - before, 2n);
  assert.equal(select(first, second, first), first);
  assert.throws(() => select(false, 1n), TypeError);
}
assert.equal(__absoluteValue(-0), 0);
assert.equal(__absoluteValue(-1n), 1n);
""",
    )

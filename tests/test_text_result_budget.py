"""Portable field splitting and a shared allowance for bounded text results."""

import json
from itertools import product
from pathlib import Path

import pytest

from utf.thirsty_lang import text_tools
from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.invocation_instructions import CallInstruction
from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.typesys import ReservoirType, StringType

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write
from .test_total_sequence_limit import run_sequences

IMPORT = 'import "thirst::text" as t\n'


def test_documented_fields_and_formatter(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Splitting text into fields\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    formatted = format_program(parse(example))
    assert format_program(parse(formatted)) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted),
        output="['north', 'west']\n['a', 'b', '']\na/b/\nblue red\n",
    )


def test_literal_module_examples_and_exact_node_charges(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Literal Unicode text tools\n", 1
    )[1]
    example = section.split("```thirsty\n", 1)[1].split("```", 1)[0]
    run_both(
        tmp_path, *compile_program(tmp_path, example), output="alpha / café / beta\n"
    )

    cases = []
    for value, needle, count in product(
        ("", "aaaa", "😀::a::😀", "a\u0301", "é"), ("aa", "::", "😀", "x"), (0, 1, 3)
    ):
        fields = value.split(needle, count)
        expected = value.replace(needle, "$&🌊", count)
        assert text_tools.split(value, needle, count) == fields
        assert text_tools.replace(value, needle, "$&🌊", count) == expected
        cases.append(
            [
                value,
                needle,
                count,
                fields,
                expected,
                len(fields) + sum(map(units, fields)),
                units(expected),
                units(value),
            ]
        )
    run_node_probe(
        tmp_path,
        "const cases = " + json.dumps(cases) + ";\n" + r"""
const assert = require('node:assert/strict');
const text = __textModule();
for (const [value, sep, count, pieces, result, splitCost, replaceCost, joinCost] of cases) {
  const before = __sequenceUnitsLeft;
  const fields = text.get('split')(value, sep, BigInt(count));
  assert.deepEqual(fields, pieces);
  assert.equal(before - __sequenceUnitsLeft, BigInt(splitCost));
  assert.equal(text.get('replace')(value, sep, '$&🌊', BigInt(count)), result);
  assert.equal(before - __sequenceUnitsLeft, BigInt(splitCost + replaceCost));
  assert.equal(text.get('join')(fields, sep), value);
  assert.equal(before - __sequenceUnitsLeft, BigInt(splitCost + replaceCost + joinCost));
}
""",
    )


def test_split_type_and_argument_contracts():
    program = parse('drink fields = split("a b", none)\n')
    module = check_module_ir(program)
    instruction = module.invocation_instruction(
        program.stmts[0].init_expr, CallInstruction
    )
    assert isinstance(instruction.result_type, ReservoirType)
    assert isinstance(instruction.result_type.inner_type, StringType)
    for rejected, code in [
        ("split()", "E030"),
        ('split("x", ",", 1)', "E030"),
        ("split(false)", "E901"),
        ("split(none)", "E901"),
        ('split("x", 3)', "E901"),
        ('split("x", sep: "x")', "E901"),
        ('drink n: Int = split("x")[0]', "E021"),
    ]:
        assert code in [e.code for e in check(rejected)], rejected
    assert not check("glass custom(split) { return split(7) }")


def units(text):
    return len(text.encode("utf-16-le")) // 2


def test_literal_and_whitespace_split_match_reference_and_exact_costs(tmp_path):
    corpus = [
        "",
        "🌊",
        "a",
        "a::",
        "😀😀",
        "\t a \n",
        "::::",
        "::a::b::",
        "a\u0301",
        "\x1c\x1dword\x1e\x1f",
        "\ufeffa\u0085b\u3000c\u00a0",
        "aaa",
        "\u200b",
    ]
    corpus += [
        f"{chr(i)}alpha{chr(i)}beta{chr(i)}"
        for i in range(0x110000)
        if chr(i).isspace()
    ]
    cases = []
    for value, sep in product(corpus, (None, " ", "a", "aa", "::", "😀", "\u0301")):
        expected = value.split(sep)
        assert BUILTINS["split"](value, sep) == expected
        if sep is None:
            assert BUILTINS["split"](value) == expected
        cases.append([value, sep, expected, len(expected) + sum(map(units, expected))])
    run_node_probe(
        tmp_path,
        "const cases = " + json.dumps(cases) + ";\n" + r"""
const assert = require('node:assert/strict');
for (const [value, sep, fields, units] of cases) {
  const before = __sequenceUnitsLeft;
  assert.deepEqual(__splitFields(value, sep), fields);
  assert.equal(before - __sequenceUnitsLeft, BigInt(units));
  if (sep === null) assert.deepEqual(__splitFields(value), fields);
}
assert.deepEqual(__textModule().get('trim')('\x1cx\x1c'), '\x1cx\x1c');
""",
    )


def test_piece_limit_before_result_and_zero_budget_failures(tmp_path):
    words = "x " * text_tools.MAX_PARTS
    assert len(BUILTINS["split"](words)) == text_tools.MAX_PARTS
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=0))
    try:
        with domain.enter():
            with pytest.raises(ValueError, match="part limit"):
                BUILTINS["split"](words + "y")
            with pytest.raises(ValueError, match="part limit"):
                BUILTINS["split"]("," * text_tools.MAX_PARTS, ",")
            with pytest.raises(ValueError, match="UTF-8 byte limit"):
                BUILTINS["split"]("🌊" * (text_tools.MAX_TEXT_BYTES // 4 + 1))
            with pytest.raises(ValueError, match="scalar"):
                BUILTINS["split"]("\ud800")
            assert BUILTINS["split"](" \t\n") == []
            assert text_tools.join([], "😀") == ""
            assert text_tools.replace("aa", "a", "") == ""
    finally:
        domain.close()
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const words = 'x '.repeat(__textMaxParts);
assert.equal(__splitFields(words).length, __textMaxParts);
const before = __sequenceUnitsLeft;
assert.throws(() => __splitFields(words + 'y'), /part limit/);
assert.throws(() => __splitFields(','.repeat(__textMaxParts), ','), /part limit/);
assert.throws(() => __splitFields('🌊'.repeat(__textMaxBytes / 4 + 1)), /byte limit/);
assert.throws(() => __splitFields('\ud800'), /scalar/);
assert.deepEqual(__splitFields(' \t\n'), []);
assert.equal(__sequenceUnitsLeft, before);
""",
    )


@pytest.mark.parametrize(
    ("fn", "args", "cost"),
    [
        (BUILTINS["split"], ("😀,,a", ","), 6),
        (BUILTINS["split"], (" 😀 a ",), 5),
        (BUILTINS["split"], ("", ","), 1),
        (text_tools.split, ("ab::c::", "::", 1), 7),
        (text_tools.split, ("a😀", "a", 0), 4),
        (text_tools.join, (["😀", "x"], "->"), 5),
        (text_tools.replace, ("xaa", "a", "😀", 1), 4),
        (text_tools.replace, ("😀", "missing", "X"), 2),
        (text_tools.replace, ("aaaa", "aa", "$&"), 4),
    ],
)
def test_partial_and_complete_charges(fn, args, cost):
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=cost))
    try:
        with pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR):
            with domain.enter():
                fn(*args)
                BUILTINS["split"]("", ",")
        with domain.enter():
            fn(*args)
    finally:
        domain.close()


@pytest.mark.parametrize(
    "expression",
    [
        'split("a  b")',
        'split("a::b", "::")',
        't.split("a::b", "::")',
        't.join(["a", "b"], "::")',
        't.replace("aaa", "a", "xx", 1)',
    ],
)
def test_exact_four_unit_result_and_one_short_fail_closed(tmp_path, expression):
    program = (
        IMPORT
        + f'spillage {{ {expression} }} error {{ pour "caught" }}\npour "complete"\n'
    )
    run_sequences(tmp_path, program, 4, output="complete\n")
    run_sequences(tmp_path, program, 3, stopped=True)


def test_cross_module_and_combined_allowance(tmp_path):
    write(
        tmp_path / "fields.thirsty",
        'glass parse_row(row: String) { return split(row, ",") }\n',
    )
    program = IMPORT + """import "fields.thirsty" as lib
drink fields = lib.parse_row("🌊,a")
drink line = t.join(fields, "::")
drink changed = t.replace(line, "a", "🌊")
pour changed
"""
    # 5 units for the fields, 5 for the join, 6 for the replacement.
    run_sequences(tmp_path, program, 16, output="🌊::🌊\n")
    run_sequences(tmp_path, program, 15, stopped=True)


def test_invalid_inputs_do_not_spend_result_units_and_deny_stays_terminal(tmp_path):
    text = IMPORT + """drink fields = split
drink mistakes: Any = []
glass invalid(value, delimiter) {
    spillage { fields(value, delimiter) } error { push(mistakes, 1) }
}
invalid(42, none)
invalid("text", false)
invalid("text", "")
spillage { t.split("x", "x", -1) } error { push(mistakes, 1) }
spillage { t.replace("x", "", "z") } error { push(mistakes, 1) }
pour [size(mistakes), fields(" "), t.join([], "xx"), t.replace("x", "x", "")]
"""
    run_sequences(tmp_path, text, 0, output="[5, [], '', '']\n")
    denied = tmp_path / "deny"
    denied.mkdir()
    source, artifact, policy = compile_program(
        denied, 'pour split("public text")\n', "when true => DENY\n"
    )
    for mode, entry in (("run", source), ("run-js", artifact)):
        launch(
            denied,
            mode,
            entry,
            "--policy",
            policy,
            "--authority",
            "test",
            code=2,
            output="",
            error="governance denied",
        )

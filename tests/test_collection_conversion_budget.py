"""Sequence conversion costs, strict UTF-8 and shallow aliasing across hosts."""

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
from utf.thirsty_lang.sequences import MAX_SEQUENCE_RESULT_UNITS

from .test_governed_js_host import run_node_probe
from .test_total_sequence_limit import run_sequences

COL = STDLIB_MODULES["thirst::collections"]()
IMPORT = 'import "thirst::collections" as c\n'


def test_guide_conversion_pipeline(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Converting text and binary data\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, example, 14, output="4\n1\n")
    run_sequences(tmp_path, example, 13, stopped=True)


@pytest.mark.parametrize(
    ("name", "source", "cost", "size"),
    [
        ("tuple", "[1, 2, 3]", 3, 3),
        ("to_list", "c.set([1, 1, 2])", 4, 2),
        ("bytes", "[0, 255]", 2, 2),
        ("encode_utf8", '"aΩ🌊"', 7, 7),
        ("decode_utf8", "[97,206,169,240,159,140,138]", 4, 3),
    ],
)
def test_exact_and_one_short_through_alias(tmp_path, name, source, cost, size):
    program = IMPORT + f"""drink convert = c.{name}
spillage {{ pour size(convert({source})) }} error {{ pour "caught" }}
"""
    run_sequences(tmp_path, program, cost, output=f"{size}\n")
    run_sequences(tmp_path, program, cost - 1, stopped=True)


def test_zero_budget_allows_empty_conversions_and_invalid_utf8(tmp_path):
    program = (
        IMPORT + """spillage { c.decode_utf8([237, 160, 128]) } error { pour "utf8" }
spillage { c.decode_utf8([true]) } error { pour "byte" }
spillage { c.bytes(3) } error { pour "source" }
pour size(c.decode_utf8(c.bytes(c.tuple(c.to_list(c.encode_utf8(""))))))
"""
    )
    run_sequences(tmp_path, program, 0, output="utf8\nbyte\nsource\n0\n")


def test_fixed_size_byte_reservation_survives_invalid_element(tmp_path):
    program = IMPORT + """spillage { c.bytes([true, 1, 2]) } error { pour "invalid" }
pour c.to_list([7])
"""
    run_sequences(tmp_path, program, 4, output="invalid\n[7]\n")
    run_sequences(tmp_path, program, 3, output="invalid\n", stopped=True)
    run_sequences(tmp_path, program, 2, stopped=True)


def test_immutable_reuse_and_shallow_copies(tmp_path):
    program = IMPORT + """drink child = [3]
drink source = [child]
drink original = c.tuple(source)
drink copied = c.to_list(c.tuple(original))
push(source, [8])
push(child, 4)
pour copied
pour size(c.bytes(c.bytes([0, 1])))
"""
    run_sequences(tmp_path, program, 7, output="[[3, 4]]\n2\n")
    run_sequences(tmp_path, program, 6, output="[[3, 4]]\n", stopped=True)


@pytest.mark.parametrize(
    ("name", "value", "result", "steps", "units"),
    [
        ("tuple", [7, 8], (7, 8), 2, 2),
        ("to_list", b"abc", [97, 98, 99], 3, 3),
        ("bytes", [0, 127, 255], b"\x00\x7f\xff", 3, 3),
        (
            "encode_utf8",
            "\x7f\x80\u07ff\u0800\uffff\U00010000",
            b"\x7f\xc2\x80\xdf\xbf\xe0\xa0\x80\xef\xbf\xbf\xf0\x90\x80\x80",
            21,
            15,
        ),
        ("decode_utf8", b"\xef\xbb\xbf\xf0\x9f\x8c\x8a", "\ufeff🌊", 7, 3),
    ],
)
def test_exact_visit_costs_and_fresh_runs(name, value, result, steps, units):
    domain = ExecutionDomain(
        ExecutionLimits(max_steps=steps, max_total_sequence_units=units)
    )
    try:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            assert COL[name](value) == result
            assert domain.remaining_steps() == 0
            charge_sequence_result(1)
        with domain.enter():
            assert COL[name](value) == result
    finally:
        domain.close()
    short = ExecutionDomain(
        ExecutionLimits(max_steps=steps - 1, max_total_sequence_units=units)
    )
    try:
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            short.enter(),
        ):
            COL[name](value)
    finally:
        short.close()


@pytest.mark.parametrize("offset", [4093, 4094, 4095, 4096, 8191])
def test_decoder_boundaries_and_error_offsets(offset):
    text = "a" * offset + "🌊\ufeff"
    assert COL["decode_utf8"](text.encode()) == text
    for tail in (b"\xf0\x9f", b"\xf0\x9f\x8cA", b"\xc0\x80"):
        data = b"a" * offset + tail
        with pytest.raises(UnicodeDecodeError) as expected:
            data.decode()
        with pytest.raises(UnicodeDecodeError) as actual:
            COL["decode_utf8"](data)
        assert actual.value.args == expected.value.args


def test_individual_limit_and_invalid_scalars():
    oversized = b"a" * (MAX_SEQUENCE_RESULT_UNITS + 1)
    for op in ("tuple", "bytes", "to_list", "decode_utf8"):
        with pytest.raises(ValueError, match="Sequence resource limit"):
            COL[op](oversized)
    with pytest.raises(ValueError, match="Sequence resource limit"):
        COL["encode_utf8"]("🌊" * (MAX_SEQUENCE_RESULT_UNITS // 4 + 1))
    with pytest.raises(UnicodeEncodeError) as exc:
        COL["encode_utf8"]("a\ud800")
    assert exc.value.start == 1


def test_node_visit_counts_strict_boundaries_and_accounting(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const lib = __collections();
const decode = lib.get('decode_utf8');
function measured(name, value, steps, units) {
  const before = __steps, left = __sequenceUnitsLeft;
  const result = lib.get(name)(value);
  assert.equal(__steps-before, BigInt(steps));
  assert.equal(left-__sequenceUnitsLeft, BigInt(units));
  return result;
}
const pair = measured('tuple',[7n,8n],2,2);
assert.deepEqual(measured('to_list',pair,2,2),[7n,8n]);
measured('bytes',[0n,127n,255n],3,3);
measured('encode_utf8','\x7f\x80\u07ff\u0800\uffff\u{10000}',21,15);
assert.equal(measured('decode_utf8',[239n,187n,191n,240n,159n,140n,138n],7,3),'\ufeff🌊');
for (const n of [4093,4094,4095,4096,8191]) {
  const text = 'a'.repeat(n)+'🌊\ufeff';
  const bytes = Array.from(Buffer.from(text), BigInt);
  assert.equal(measured('decode_utf8',bytes,bytes.length,text.length),text);
  const left = __sequenceUnitsLeft;
  for (const bad of [[240n,159n],[240n,159n,140n,65n],[192n,128n]]) {
    assert.throws(()=>decode([...Array(n).fill(97n),...bad]),/Invalid UTF-8/);
  }
  assert.equal(__sequenceUnitsLeft,left);
}
for (const name of ['tuple','bytes','to_list','decode_utf8']) {
  assert.throws(()=>lib.get(name)(Array(__sequenceLimit+1)),/sequence resource limit/i);
}
assert.throws(()=>lib.get('encode_utf8')('🌊'.repeat(Math.floor(__sequenceLimit/4)+1)),/sequence resource limit/i);
""",
    )

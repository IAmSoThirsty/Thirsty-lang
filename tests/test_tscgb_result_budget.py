"""Shared step and result budgets for the governed TSCG-B text profile."""

import json
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.js_tscgb import TSCGB_RUNTIME
from utf.thirsty_lang.module_system import _make_tscgb_module
from utf.tscg_b.core import HEADER_SIZE, MIN_FRAME_SIZE, encode_text

from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch
from .test_portable_binary_files import WRITE, prepare
from .test_portable_tscgb import FRAME_IMPORT
from .test_total_sequence_limit import run_sequences


def test_guide_round_trip_spends_one_shared_allowance(tmp_path):
    guide = Path(__file__).parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Portable TSCG-B text frames\n", 1
    )[1]
    source = section.split("```thirsty\n", 1)[1].split("```", 1)[0]
    run_sequences(tmp_path, source, 59, output="water λ\n")
    run_sequences(tmp_path, source, 58, stopped=True)


@pytest.mark.parametrize(
    ("expr", "cost"),
    [
        ('frames.encode("")', 44),
        ('frames.encode("💧")', 48),
        (f'frames.decode({list(encode_text("💧"))})', 2),
        ('frames.decode(frames.encode("💧"))', 50),
    ],
)
def test_exact_budget_or_uncatchable_stop(tmp_path, expr, cost):
    source = FRAME_IMPORT + f"""spillage {{ {expr} }} error {{ pour "caught" }}
pour "continued"
"""
    run_sequences(tmp_path, source, cost, output="continued\n")
    run_sequences(tmp_path, source, cost - 1, stopped=True)


def test_rejected_frames_no_charge_and_no_refund(tmp_path):
    wire = encode_text("x")
    damaged = wire[:-1] + bytes([wire[-1] ^ 1])
    empty = list(encode_text(""))
    source = FRAME_IMPORT + f"""drink earlier = "a" + "b"
spillage {{ frames.decode({list(damaged)}) }} error {{ pour "rejected" }}
pour frames.decode({empty}) == ""
pour frames.decode({list(wire)})
"""
    run_sequences(tmp_path, source, 3, output="rejected\nTrue\nx\n")
    run_sequences(tmp_path, source, 2, stopped=True, output="rejected\nTrue\n")
    run_sequences(
        tmp_path,
        FRAME_IMPORT + f'pour frames.decode({empty}) == ""\n',
        0,
        output="True\n",
    )


def blocks(n):
    return (n + 255) // 256


@pytest.mark.parametrize(
    "text",
    [
        "",
        "a" * 212,
        "a" * 213,
        "z" * 248,
        "z" * 249,
        "a" * 256,
        "a" * 257,
        "💧" * 257,
        "\ufeffλ💧",
        "💧" * 16383 + "abc",
    ],
    ids=[
        "empty",
        "wire-256",
        "wire-257",
        "crc-256",
        "crc-257",
        "text-256",
        "text-257",
        "astral",
        "bom",
        "maximum",
    ],
)
def test_native_boundaries_on_both_hosts(tmp_path, monkeypatch, text):
    payload = text.encode("utf8")
    frame = encode_text(text)
    width = len(text.encode("utf-16-le")) // 2
    size = len(payload) + MIN_FRAME_SIZE
    crc = blocks(HEADER_SIZE + len(payload))
    enc_steps = blocks(len(text)) + crc
    dec_steps = blocks(size) + crc
    steps = enc_steps + 2 * dec_steps
    units = size + 2 * width
    codec = _make_tscgb_module()
    limits = ExecutionLimits(max_steps=steps, max_total_sequence_units=units)
    completed = False
    # A stop caught within the domain must also propagate at exit.
    with (
        closing(ExecutionDomain(limits)) as d,
        pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
        d.enter(),
    ):
        assert codec["encode"](text) == frame
        assert d.remaining_steps() == 2 * dec_steps
        assert codec["decode"](frame) == text
        assert d.remaining_steps() == dec_steps
        assert codec["decode"](list(frame)) == text
        assert d.remaining_steps() == 0
        with pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR):
            charge_sequence_result(1)
        completed = True
    assert completed, "stopped before the one-unit overrun"
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", str(steps))
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", str(units))
    run_node_probe(
        tmp_path,
        TSCGB_RUNTIME + f"""
const check = require('node:assert/strict');
const codec = __stdlib.get('thirst::tscgb')();
const text = {json.dumps(text)};
const value = codec.get('encode')(text);
check.equal(__steps,{enc_steps}n);
check.equal(__sequenceUnitsLeft,{2*width}n);
check.equal(codec.get('decode')(value),text);
check.equal(__steps,{enc_steps+dec_steps}n);
check.equal(__sequenceUnitsLeft,{width}n);
const octets = Array.from(Buffer.from('{frame.hex()}', 'hex'), n => BigInt(n));
check.equal(codec.get('decode')(octets),text);
check.equal(__steps,{steps}n);
check.equal(__sequenceUnitsLeft,0n);
""",
    )


def test_failed_validation_and_partial_scans_spend_only_steps(tmp_path, monkeypatch):
    codec = _make_tscgb_module()
    wire = encode_text("a" * 249)
    bad = wire[:-1] + bytes([wire[-1] ^ 1])
    limits = ExecutionLimits(max_steps=10, max_total_sequence_units=0)
    completed = False
    with (
        closing(ExecutionDomain(limits)) as d,
        pytest.raises(ExecutionStopped, match="step limit exceeded"),
        d.enter(),
    ):
        for invalid in ["x" * 65536, "💧" * 16384, "a" * 256 + "\ud800"]:
            with pytest.raises(ValueError):
                codec["encode"](invalid)
        with pytest.raises(ValueError):
            codec["decode"]([0] * 65580)
        assert d.remaining_steps() == 10
        for value, expected in [
            ([-1] + [0] * 300, 9),
            ([0] * 256 + [True], 7),
            (b"\x00" * 300, 5),
            (bad, 1),
        ]:
            with pytest.raises(ValueError):
                codec["decode"](value)
            assert d.remaining_steps() == expected
        with pytest.raises(ExecutionStopped, match="step limit exceeded"):
            codec["decode"](bad)
        completed = True
    assert completed, "stopped before the final octet scan"
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "10")
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", "0")
    run_node_probe(
        tmp_path,
        TSCGB_RUNTIME + f"""
const check = require('node:assert/strict');
const codec = __stdlib.get('thirst::tscgb')();
const invalid = e => !__isTerminal(e);
for (const text of ['x'.repeat(65536),'💧'.repeat(16384),'a'.repeat(256)+'\\ud800']) {{
  check.throws(() => codec.get('encode')(text), invalid);
}}
const decode = codec.get('decode');
check.throws(() => decode(Array(65580).fill(0n)), invalid);
check.equal(__steps,0n);
const bad = Array.from(Buffer.from('{bad.hex()}', 'hex'), n => BigInt(n));
for (const [value,steps] of [
  [[-1n,...Array(300).fill(0n)],1n],[[...Array(256).fill(0n),true],3n],
  [Array(300).fill(0n),5n],[bad,9n]
]) {{
  check.throws(() => decode(value), invalid);
  check.equal(__steps,steps);
}}
check.equal(__sequenceUnitsLeft,0n);
check.throws(() => decode(bad), e => __isTerminal(e) && e.message.includes('step limit exceeded'));
""",
    )


@pytest.mark.parametrize(
    ("steps", "units", "error"),
    [
        (1, 0, "step limit exceeded"),
        (2, 0, TOTAL_SEQUENCE_LIMIT_ERROR),
        (2, 301, "step limit exceeded"),
        (3, 301, "step limit exceeded"),
    ],
)
def test_text_scan_precedes_reservation_then_checksum(
    tmp_path, monkeypatch, steps, units, error
):
    limits = ExecutionLimits(max_steps=steps, max_total_sequence_units=units)
    with (
        closing(ExecutionDomain(limits)) as d,
        pytest.raises(ExecutionStopped, match=error),
        d.enter(),
    ):
        _make_tscgb_module()["encode"]("a" * 257)
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", str(steps))
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", str(units))
    run_node_probe(
        tmp_path,
        TSCGB_RUNTIME + f"""
const check = require('node:assert/strict');
const encode = __stdlib.get('thirst::tscgb')().get('encode');
check.throws(() => encode('a'.repeat(257)),
             e => __isTerminal(e) && e.message.includes({json.dumps(error)}));
""",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_budget_exhaustion_precedes_binary_publication(tmp_path, host):
    destination = tmp_path / "report.tscgb"
    destination.write_bytes(b"prior report")
    source, policy = prepare(
        tmp_path,
        host,
        FRAME_IMPORT + """spillage {
    fs.write_bytes_atomic("report.tscgb",frames.encode("water λ"))
    pour "published"
} error { pour "caught" }
""",
        write_targets=(WRITE + destination.name,),
    )
    for budget in (51, 52):
        launch(
            tmp_path,
            host,
            source,
            "--policy",
            policy,
            "--authority",
            "writer",
            "--max-total-sequence-units",
            budget,
            code=int(budget < 52),
            output="" if budget < 52 else "published\n",
            error=TOTAL_SEQUENCE_LIMIT_ERROR if budget < 52 else None,
        )
        assert destination.read_bytes() == (
            b"prior report" if budget < 52 else encode_text("water λ")
        )

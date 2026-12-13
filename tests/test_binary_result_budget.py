"""Cumulative result costs for fixed-width integer fields on both hosts."""

import json
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang.binary_codec import MAX_WIDTH, decode_int, encode_int
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.js_binary import BINARY_RUNTIME

from .test_function_effect_bounds import compile_program
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch
from .test_portable_binary_codec import ALLOW_BINARY, ALLOW_STDOUT, BINARY, DENY
from .test_total_sequence_limit import run_sequences


def test_documented_binary_round_trip(tmp_path):
    guide = Path(__file__).parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Binary integer fields\n", 1)[
        1
    ]
    source = section.split("```thirsty\n", 1)[1].split("```", 1)[0]
    run_sequences(tmp_path, source, 2, output="-258\n")
    run_sequences(tmp_path, source, 1, stopped=True)


@pytest.mark.parametrize(
    ("value", "width", "order", "signed"),
    [
        (255, 1, "big", False),
        (-128, 1, "little", True),
        (9007199254740993, 8, "little", False),
        (-1, MAX_WIDTH, "big", True),
    ],
)
def test_exact_allowance_or_terminal_stop(tmp_path, value, width, order, signed):
    source = BINARY + f"""spillage {{
    drink field = binary.encode_int({value},{width},"{order}",{str(signed).lower()})
    pour binary.decode_int(field,"{order}",{str(signed).lower()})
}} error {{ pour "caught" }}
pour "continued"
"""
    run_sequences(tmp_path, source, width, output=f"{value}\ncontinued\n")
    run_sequences(tmp_path, source, width - 1, stopped=True)


def test_cross_codec_charges_survive_recoverable_errors(tmp_path):
    source = BINARY + """import "thirst::tscgb" as frames
drink first = binary.encode_int(255,1,"little",false)
spillage { binary.encode_int(128,1,"big",true) } error {
    drink packet = frames.encode("")
    drink tail = binary.encode_int(-32768,2,"little",true)
    pour length(packet)
    pour binary.decode_int(tail,"little",true)
}
"""
    # The discarded first result, empty frame, and signed field cost 1 + 44 + 2.
    run_sequences(tmp_path, source, 47, output="44\n-32768\n")
    run_sequences(tmp_path, source, 46, stopped=True)


def test_declined_fields_can_be_handled_at_zero(tmp_path):
    source = (
        BINARY
        + """spillage { binary.encode_int(1,4097,"big",false) } error { pour "width" }
spillage { binary.encode_int(1,1,"native",true) } error { pour "order" }
spillage { binary.encode_int(-1,1,"little",false) } error { pour "unsigned" }
spillage { binary.encode_int(-129,1,"big",true) } error { pour "signed" }
"""
    )
    run_sequences(tmp_path, source, 0, output="width\norder\nunsigned\nsigned\n")


@pytest.mark.parametrize("width", [1, 255, 256, 257, 512, 513, 4095, 4096])
def test_decode_is_scalar_and_repeated_encoding_is_charged(
    tmp_path, monkeypatch, width
):
    blocks = (width + 255) // 256
    limits = ExecutionLimits(max_steps=blocks * 4, max_total_sequence_units=width * 2)
    reached_overrun = False
    with (
        closing(ExecutionDomain(limits)) as d,
        pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
        d.enter(),
    ):
        wire = encode_int(-1, width, "big", True)
        assert d.remaining_steps() == 3 * blocks
        assert encode_int(-1, width, "big", True) == wire
        assert decode_int(wire, "little", True) == -1
        assert d.remaining_steps() == blocks
        reached_overrun = True
        encode_int(-1, width, "big", True)
    assert reached_overrun
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", str(4 * blocks))
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", str(2 * width))
    run_node_probe(
        tmp_path,
        BINARY_RUNTIME + f"""
const check = require('node:assert/strict');
const fields = __stdlib.get('thirst::binary')();
const encode = () => fields.get('encode_int')(-1n, {width}n, 'big', true);
const wire = encode();
check.equal(__steps,{blocks}n);
check.equal(__sequenceUnitsLeft,{width}n);
encode();
check.equal(__sequenceUnitsLeft,0n);
check.equal(fields.get('decode_int')(wire,'little',true),-1n);
check.equal(__steps,{3*blocks}n);
check.throws(encode,e => __isTerminal(e) && e.message.includes({json.dumps(TOTAL_SEQUENCE_LIMIT_ERROR)}));
check.equal(__steps,{4*blocks}n);
""",
    )


@pytest.mark.parametrize(
    ("steps", "value", "reason"),
    [
        (1, 0, "step limit exceeded"),
        (1, -1, "step limit exceeded"),
        (2, 0, TOTAL_SEQUENCE_LIMIT_ERROR),
    ],
)
def test_step_check_precedes_range_then_reservation(
    tmp_path, monkeypatch, steps, value, reason
):
    limits = ExecutionLimits(max_steps=steps, max_total_sequence_units=0)
    with (
        closing(ExecutionDomain(limits)) as d,
        pytest.raises(ExecutionStopped, match=reason),
        d.enter(),
    ):
        encode_int(value, 257, "big", False)
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", str(steps))
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", "0")
    run_node_probe(
        tmp_path,
        BINARY_RUNTIME + f"""
const check = require('node:assert/strict');
const encode = __stdlib.get('thirst::binary')().get('encode_int');
check.throws(() => encode({value}n,257n,'big',false),e => __isTerminal(e) && e.message.includes({json.dumps(reason)}));
""",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_atomic_binary_field_requires_units_and_authority(tmp_path, host):
    target = tmp_path / "field.bin"
    target.write_bytes(b"old")
    source = BINARY + """import "thirst::fs" as fs
spillage {
    fs.write_bytes_atomic("field.bin",binary.encode_int(-258,2,"big",true))
    pour "published"
} error { pour "caught" }
"""
    policy = (
        ALLOW_BINARY
        + ALLOW_STDOUT
        + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
    )
    grant = 'when action == "write" and target == "thirst::fs.write_bytes_atomic:field.bin" => ALLOW\n'
    for budget, allow, code, error in [
        (1, True, 1, TOTAL_SEQUENCE_LIMIT_ERROR),
        (2, False, 2, "governance denied"),
        (2, True, 0, None),
    ]:
        program, artifact, rules = compile_program(
            tmp_path, source, policy + (grant if allow else "") + DENY
        )
        launch(
            tmp_path,
            host,
            artifact if host == "run-js" else program,
            "--policy",
            rules,
            "--authority",
            "writer",
            "--max-total-sequence-units",
            budget,
            code=code,
            error=error,
            output="" if code else "published\n",
        )
        assert target.read_bytes() == (b"old" if code else b"\xfe\xfe")

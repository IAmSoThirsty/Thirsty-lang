"""Exercise exact binary integer fields through both installed language hosts."""

import pytest

from tests.test_function_effect_bounds import compile_program, run_both
from tests.test_js_source_modules import launch
from utf.thirsty_lang.binary_codec import MAX_WIDTH, decode_int, encode_int
from utf.thirsty_lang.cli import _check_source

BINARY = 'import "thirst::binary" as binary\n'
ALLOW_BINARY = 'when action == "import" and target == "thirst::binary" => ALLOW\n'
ALLOW_STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
ALLOW_COLLECTIONS = (
    'when action == "import" and target == "thirst::collections" => ALLOW\n'
)
DENY = "when true => DENY\n"


@pytest.mark.parametrize("order", ["big", "little"])
@pytest.mark.parametrize("signed", [False, True])
@pytest.mark.parametrize("width", [1, 2, 3, 8, MAX_WIDTH])
def test_integer_bounds_and_exact_round_trips(width, signed, order):
    count = 8 * width
    lower = -(1 << (count - 1)) if signed else 0
    upper = (1 << (count - int(signed))) - 1
    for value in {lower, upper, 0, 1, (upper + lower) // 2}:
        wire = encode_int(value, width, order, signed)
        assert len(wire) == width
        assert decode_int(wire, order, signed) == value
    for value in (lower - 1, upper + 1):
        with pytest.raises(ValueError, match="does not fit"):
            encode_int(value, width, order, signed)


@pytest.mark.parametrize(
    "body",
    [
        'binary.encode_int(true, 2, "big", false)',
        'binary.encode_int(1, 2.0, "big", false)',
        'binary.decode_int([0], "big", false)',
        'binary.decode_int("abc", "big", false)',
    ],
)
def test_binary_type_checks(body):
    _, diagnostics, _ = _check_source(BINARY + body)
    assert any(item.code == "E021" for item in diagnostics), diagnostics


def test_literal_wire_vectors_and_binary_files_on_both_hosts(tmp_path):
    body = (
        BINARY
        + """import "thirst::fs" as fs
import "thirst::collections" as c

glass field(value: Int, order: String) -> Bytes effects [] {
    return binary.encode_int(value, 8, order, true)
}
drink input: Bytes = fs.read_bytes("record.bin", 10)
drink payload: Int = binary.decode_int(input[0:8], "little", true)
drink label: Int = binary.decode_int(input[8:10], "big", false)
drink result: Bytes = field(payload, "big")
pour payload
pour label
pour result == c.bytes([0, 32, 0, 0, 0, 0, 0, 1])
pour binary.encode_int(-2, 3, "big", true) == c.bytes([255, 255, 254])
pour binary.decode_int(c.bytes([254, 255, 255]), "little", true)
pour binary.decode_int(c.bytes([254, 255, 255]), "little", false)
fs.write_bytes_atomic("field.bin", result)
"""
    )
    record = bytes([1, 0, 0, 0, 0, 0, 32, 0, 0, 255])
    (tmp_path / "record.bin").write_bytes(record)
    policy = (
        ALLOW_BINARY
        + ALLOW_STDOUT
        + ALLOW_COLLECTIONS
        + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
        + 'when action == "read" and target == "thirst::fs.read_bytes:record.bin" => ALLOW\n'
        + 'when action == "write" and target == "thirst::fs.write_bytes_atomic:field.bin" => ALLOW\n'
        + DENY
    )
    source, artifact, rules = compile_program(tmp_path, body, policy)
    for host, path in (("run", source), ("run-js", artifact)):
        target = tmp_path / "field.bin"
        assert not target.exists()
        launch(
            tmp_path,
            host,
            path,
            "--policy",
            rules,
            "--authority",
            "recorder",
            output="9007199254740993\n255\nTrue\nTrue\n-2\n16777214\n",
        )
        assert target.read_bytes() == bytes([0, 32, 0, 0, 0, 0, 0, 1])
        target.rename(tmp_path / f"{host}.bin")


def test_bad_formats_and_bounds_never_return_a_value(tmp_path):
    source = (
        BINARY
        + """import "thirst::collections" as c
drink fake_width: Any = true
drink fake_flag: Any = 1
drink fake_bytes: Any = [0]
drink huge_width: Int = 1000000000000000000000
drink widest: Bytes = binary.encode_int(-1, 4096, "little", true)
pour length(widest)
pour widest[4095]
pour binary.decode_int(widest, "little", true)
"""
    )
    cases = (
        'binary.encode_int(1, fake_width, "big", false)',
        'binary.encode_int(1, 1, "big", fake_flag)',
        'binary.decode_int(fake_bytes, "big", false)',
        'binary.decode_int(c.bytes(), "big", false)',
        'binary.decode_int(c.bytes([0]) * 4097, "big", false)',
        'binary.decode_int(widest, "native", false)',
        'binary.encode_int(1, huge_width, "big", false)',
        'binary.encode_int(1, -1, "big", false)',
        'binary.encode_int(1, 0, "big", false)',
        'binary.encode_int(-1, 1, "big", false)',
        'binary.encode_int(256, 1, "big", false)',
        'binary.encode_int(-129, 1, "big", true)',
        'binary.encode_int(128, 1, "big", true)',
    )
    for index, expr in enumerate(cases):
        source += (
            f'spillage {{ {expr}; pour "accepted" }} '
            f'error {{ pour "declined {index}" }}\n'
        )
    run_both(
        tmp_path,
        *compile_program(
            tmp_path, source, ALLOW_BINARY + ALLOW_COLLECTIONS + ALLOW_STDOUT + DENY
        ),
        output="4096\n255\n-1\n"
        + "".join(f"declined {index}\n" for index in range(len(cases))),
    )


def test_codec_import_requires_authority(tmp_path):
    run_both(
        tmp_path,
        *compile_program(
            tmp_path,
            BINARY + 'pour length(binary.encode_int(1, 4, "big", false))\n',
            ALLOW_STDOUT + DENY,
        ),
        code=2,
        output="",
        error="thirst::binary",
    )


@pytest.mark.parametrize("width", [1, 4096])
def test_conversion_charges_active_budget(tmp_path, width):
    source, artifact, policy = compile_program(
        tmp_path,
        BINARY + f'pour length(binary.encode_int(1, {width}, "big", false))\n',
        ALLOW_BINARY + ALLOW_STDOUT + DENY,
    )
    for command, program in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            program,
            "--policy",
            policy,
            "--authority",
            "codec-user",
            "--max-steps",
            "15",
            code=0 if width == 1 else 1,
            output="1\n" if width == 1 else "",
            error=None if width == 1 else "step limit exceeded",
        )

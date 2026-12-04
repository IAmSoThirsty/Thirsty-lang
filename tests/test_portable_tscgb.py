"""Installed-host conformance for the TSCG-B v1 text profile."""

import hashlib
import json
import shutil
import struct
import zlib

import pytest

from utf.thirsty_lang.js_tscgb import TSCGB_RUNTIME
from utf.tscg_b.core import FLAG_EOF, HEADER_SIZE, encode_text, pack_text

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write

FRAME_IMPORT = 'import "thirst::tscgb" as frames\n'
IMPORT = 'when action == "import" and target == "thirst::tscgb" => ALLOW\n'
COLLECTIONS = 'when action == "import" and target == "thirst::collections" => ALLOW\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_same_frame_bytes_and_payload_on_both_hosts(tmp_path):
    value = '\ufeff  water λ 💧 \\ "waves"\n  '
    expected_frame = json.dumps(list(encode_text(value)))
    literal = json.dumps(value, ensure_ascii=False)
    source = (
        FRAME_IMPORT
        + 'import "thirst::collections" as collections\n'
        + "glass make(value: String) effects [] { return frames.encode(value) }\n"
        + f"drink text = {literal}\n"
        + f"drink expected = {expected_frame}\n"
        + "drink frame = make(text)\n"
        + "pour collections.kind(frame)\n"
        + "pour frame == collections.bytes(expected)\n"
        + "pour frames.decode(frame) == text\n"
        + "pour frames.decode(expected) == text\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, IMPORT + COLLECTIONS + STDOUT + DENY),
        output="bytes\nTrue\nTrue\nTrue\n",
    )


def test_text_and_frame_limits_on_both_hosts(tmp_path):
    source = FRAME_IMPORT + """drink message = "💧" * 16383 + "abc"
drink wire = frames.encode(message)
pour length(wire)
pour frames.decode(wire) == message
pour length(frames.encode(""))
pour frames.decode(frames.encode("")) == ""
spillage { frames.encode(message + "x"); pour "oversize text accepted" }
error { pour "oversize text rejected" }
spillage { frames.decode([0] * 65580); pour "oversize frame accepted" }
error { pour "oversize frame rejected" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, IMPORT + STDOUT + DENY),
        output="65579\nTrue\n44\nTrue\noversize text rejected\noversize frame rejected\n",
    )


def test_invalid_frames_never_release_text_on_either_host(tmp_path):
    frame = encode_text("water")
    invalid_utf8 = frame[:6] + struct.pack("!H", 1) + b"\xff"
    checksum = struct.pack("!I", zlib.crc32(invalid_utf8))
    invalid_utf8 += checksum + hashlib.sha256(invalid_utf8 + checksum).digest()
    cases = {
        "magic": b"X" + frame[1:],
        "version": frame[:4] + b"\x02" + frame[5:],
        "flags": pack_text("water", flags=FLAG_EOF),
        "truncated": frame[:-1],
        "trailing": frame + b"\x00",
        "concatenated": frame + frame,
        "CRC32": frame[:HEADER_SIZE] + b"x" + frame[HEADER_SIZE + 1 :],
        "SHA-256": frame[:-1] + bytes([frame[-1] ^ 1]),
        "UTF-8": invalid_utf8,
    }
    checks = []
    for name, malformed in cases.items():
        octets = json.dumps(list(malformed))
        checks.append(
            f'spillage {{ frames.decode({octets}); pour "accepted" }} '
            f'error {{ pour "{name} rejected" }}\n'
        )
    invalid_octets = {
        "negative": "[-1]",
        "oversize": "[256]",
        "boolean": "[true]",
        "float": "[1.0]",
        "non-list": '"bytes"',
    }
    for name, octets in invalid_octets.items():
        checks.append(
            f'spillage {{ frames.decode({octets}); pour "accepted" }} '
            f'error {{ pour "{name} rejected" }}\n'
        )
    run_both(
        tmp_path,
        *compile_program(
            tmp_path, FRAME_IMPORT + "".join(checks), IMPORT + STDOUT + DENY
        ),
        output="".join(f"{name} rejected\n" for name in (*cases, *invalid_octets)),
    )


def test_crc32_failure_is_reported_on_both_hosts(tmp_path):
    frame = bytearray(encode_text("water"))
    frame[HEADER_SIZE] ^= 1
    source = FRAME_IMPORT + f"pour frames.decode({list(frame)})\n"
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, IMPORT + STDOUT + DENY),
        code=1,
        output="",
        error="CRC32 mismatch",
    )


def test_transitive_codec_and_import_denial(tmp_path):
    library = write(
        tmp_path / "transfer.thirsty",
        FRAME_IMPORT + "glass round_trip(message) effects [] {\n"
        "    return frames.decode(frames.encode(message))\n}\n",
    )
    source = (
        'import "transfer.thirsty" as transfer\npour transfer.round_trip("portable")\n'
    )
    imports = f'when action == "import" and target == {json.dumps(str(library.resolve()))} => ALLOW\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, imports + IMPORT + STDOUT + DENY),
        output="portable\n",
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, imports + STDOUT + DENY),
        code=2,
        output="",
        error="Governance denied",
    )


def test_unused_codec_runtime_is_omitted(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for the governed artifact check")
    entry = write(tmp_path / "unrelated.thirsty", "pour 2\n")
    policy = write(tmp_path / "unrelated.tarl", STDOUT + DENY)
    launch(tmp_path, "build", entry, "--policy", policy)
    assert "__tscgbCRC32" not in entry.with_suffix(".js").read_text(encoding="utf-8")


def test_node_codec_charges_its_bounded_scan_to_the_host(tmp_path, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "4")
    run_node_probe(
        tmp_path,
        TSCGB_RUNTIME + r"""
const assert = require('node:assert/strict');
const frames = __stdlib.get('thirst::tscgb')();
assert.throws(() => frames.get('encode')('a'.repeat(4096)), /step limit exceeded/);
""",
    )

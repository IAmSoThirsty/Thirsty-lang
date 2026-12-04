"""The editor preview accepts the same v1 text frames as the reference codec."""

import hashlib
import json
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from utf.tscg_b.core import decode_text, encode_text, pack_text


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Node is required for the editor"
)
def test_editor_frame_decoder_agrees_with_reference():
    texts = ["", "\ufeffWide text: Ω 漢字 🚂\r\n\0<&", "x" * 65535]
    valid = [encode_text(text) for text in texts]
    frame = valid[1]
    invalid_utf8_body = b"TSGB\x01\x00\x00\x01\xff"
    invalid_utf8_data = invalid_utf8_body + struct.pack(
        "!I", zlib.crc32(invalid_utf8_body)
    )
    invalid = [
        bytes([frame[0] | 0x80]) + frame[1:],
        frame[:4] + b"\x02" + frame[5:],
        pack_text("flagged", flags=1),
        frame[:-1],
        frame + valid[0],
        frame[:8] + bytes([frame[8] ^ 1]) + frame[9:],
        frame[:-1] + bytes([frame[-1] ^ 1]),
        invalid_utf8_data + hashlib.sha256(invalid_utf8_data).digest(),
        valid[-1] + b"\0",
    ]
    for candidate in invalid:
        with pytest.raises(ValueError):
            decode_text(candidate)

    decoder = (
        Path(__file__).resolve().parents[1] / "vscode-extension" / "tscgb-frame.js"
    )
    script = """
const fs = require("fs");
const { decodeFrame } = require(process.argv[1]);
const frames = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(frames.map(hex => {
    try {
        return decodeFrame(Buffer.from(hex, "hex")).text;
    } catch {
        return null;
    }
})));
"""
    completed = subprocess.run(
        ["node", "-e", script, str(decoder)],
        input=json.dumps([candidate.hex() for candidate in valid + invalid]),
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    assert json.loads(completed.stdout) == texts + [None] * len(invalid)

"""Verify raw binary files and TARL effect parity on both installed hosts."""

import hashlib
import json
import shutil

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.thirsty_lang.file_output import write_bytes_atomic
from utf.thirsty_lang.js_input import INPUT_LIMIT, read_bytes
from utf.tscg_b.core import encode_text

from .test_file_publication_receipts import inspect
from .test_js_source_modules import launch, write

FRAME_TEXT = "  water λ 💧  "
FS_IMPORT = 'import "thirst::fs" as fs\n'
READ = "thirst::fs.read_bytes:"
WRITE = "thirst::fs.write_bytes_atomic:"


def prepare(root, host, body, *, read=(), write_targets=(), denied_condition=None):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node required for portable binary file verification")
    source = write(root / "program.thirsty", FS_IMPORT + body)
    policy = write(
        root / "policy.tarl",
        'when action == "import" and target in ["thirst::fs", "thirst::tscgb"] => ALLOW\n'
        + "".join(
            f'when action == "{action}" and target == {json.dumps(target)} => ALLOW\n'
            for action, targets in (
                ("read", read),
                ("write", (*write_targets, "stdout")),
            )
            for target in targets
        )
        + (f"when {denied_condition} => DENY\n" if denied_condition else "")
        + "when true => DENY\n",
    )
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        source = source.with_suffix(".js")
    return source, policy


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_portable_frame_file_and_publication_receipt(tmp_path, host):
    root = tmp_path / "guest"
    db = tmp_path / "operator.sqlite3"
    destination = root / "report.tscgb"
    source, policy = prepare(
        root,
        host,
        'import "thirst::tscgb" as frames\n'
        f'drink frame = frames.encode("{FRAME_TEXT}")\n'
        'pour fs.write_bytes_atomic("report.tscgb", frame)\n'
        f'pour frames.decode(fs.read_bytes("report.tscgb")) == "{FRAME_TEXT}"\n',
        read=(READ + destination.name,),
        write_targets=(WRITE + destination.name,),
    )
    frame = encode_text(FRAME_TEXT)
    launch(
        root,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "frame-writer",
        "--audit-db",
        db,
        "--require-audit",
        output=f"{len(frame)}\nTrue\n",
    )
    assert destination.read_bytes() == frame
    report = inspect(db)
    (receipt,) = report["receipts"]
    assert report["valid"] and receipt["outcome"] == "published"
    digest = hashlib.sha256(str(destination).encode("utf-8")).hexdigest()
    assert receipt["destination_integrity"] == f"sha256-{digest}"
    assert FRAME_TEXT not in json.dumps(report, ensure_ascii=False)

    if host == "run-js":
        manifest = json.loads(source.with_suffix(".manifest.json").read_bytes())
        effects = manifest["build"]["supported_effects"]
        assert {"action": "read", "target_prefix": READ} in effects
        assert {"action": "write", "target_prefix": WRITE} in effects


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_raw_octets_at_limit_and_empty_round_trip(tmp_path, host):
    source, policy = prepare(
        tmp_path,
        host,
        'pour fs.write_bytes_atomic("copy.bin", fs.read_bytes("input.bin"))\n'
        'pour fs.write_bytes_atomic("empty-copy.bin", fs.read_bytes("empty.bin", 0))\n',
        read=tuple(READ + name for name in ("input.bin", "empty.bin")),
        write_targets=tuple(WRITE + name for name in ("copy.bin", "empty-copy.bin")),
    )
    octets = bytes(range(256)) * (INPUT_LIMIT // 256)
    (tmp_path / "input.bin").write_bytes(octets)
    (tmp_path / "empty.bin").write_bytes(b"")
    launch(
        tmp_path,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "binary-reader",
        output=f"{INPUT_LIMIT}\n0\n",
    )
    assert (tmp_path / "copy.bin").read_bytes() == octets
    assert (tmp_path / "empty-copy.bin").read_bytes() == b""


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_oversized_read_has_no_prefix_or_publication(tmp_path, host):
    source, policy = prepare(
        tmp_path,
        host,
        'fs.write_bytes_atomic("copy.bin", fs.read_bytes("input.bin", 1))\n',
        read=(READ + "input.bin",),
        write_targets=(WRITE + "copy.bin",),
    )
    (tmp_path / "input.bin").write_bytes(b"\x00\xff")
    destination = tmp_path / "copy.bin"
    destination.write_bytes(b"original")
    launch(
        tmp_path,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "binary-reader",
        code=1,
        output="",
    )
    assert destination.read_bytes() == b"original"
    assert {item.name for item in tmp_path.iterdir() if item.suffix == ".bin"} == {
        "input.bin",
        "copy.bin",
    }


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("denied", ["read", "write"])
def test_text_authority_cannot_dispatch_binary_effect(tmp_path, host, denied):
    root = tmp_path / "guest"
    expected_target = READ + "input.bin" if denied == "read" else WRITE + "copy.bin"
    expected_condition = f'action == "{denied}" and target == "{expected_target}"'
    source, policy = prepare(
        root,
        host,
        'fs.write_bytes_atomic("copy.bin", fs.read_bytes("input.bin"))\n',
        read=(
            (
                "thirst::fs.read_file:input.bin"
                if denied == "read"
                else READ + "input.bin"
            ),
        ),
        write_targets=(
            (
                "thirst::fs.write_file_atomic:copy.bin"
                if denied == "write"
                else WRITE + "copy.bin"
            ),
        ),
        denied_condition=expected_condition,
    )
    (root / "input.bin").write_bytes(b"\xff")
    destination = root / "copy.bin"
    destination.write_bytes(b"original")
    audit_path = tmp_path / "gate.sqlite3"
    launch(
        root,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "binary-reader",
        "--audit-db",
        audit_path,
        "--require-audit",
        code=2,
        output="",
        error="Governance denied",
    )
    assert destination.read_bytes() == b"original"
    with TarlAuditArchive(str(audit_path), create=False) as audit:
        assert audit.verify_chain().valid
        (proof,) = audit.query(verdict="DENY")
        assert proof.matched_condition == expected_condition
        assert proof.launch_binding is not None
        assert proof.launch_binding.host == (
            "node" if host == "run-js" else "reference"
        )
        assert not audit.file_publication_report().receipts


def test_reference_root_guard_uses_absolute_targets(tmp_path):
    payload = b"\x00\xff"
    incoming = tmp_path / "input.bin"
    destination = tmp_path / "copy.bin"
    incoming.write_bytes(payload)
    source, policy = prepare(
        tmp_path,
        "run",
        'pour fs.write_bytes_atomic("copy.bin", fs.read_bytes("input.bin"))\n',
        read=(str(incoming.resolve()),),
        write_targets=(str(destination.resolve()),),
    )
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--path-guard-root",
        tmp_path,
        output="2\n",
    )
    assert destination.read_bytes() == payload


def test_held_paths_preserve_the_authorized_working_directory(tmp_path, monkeypatch):
    original = tmp_path / "original"
    other = tmp_path / "other"
    original.mkdir()
    other.mkdir()
    (original / "input.bin").write_bytes(b"\xff\x00")
    (other / "input.bin").write_bytes(b"other")

    def change_cwd(path):
        assert path == str(original / "input.bin")
        monkeypatch.chdir(other)

    monkeypatch.chdir(original)
    assert read_bytes("input.bin", authorize_path=change_cwd) == b"\xff\x00"

    def authorize_output(path):
        assert path == str(original / "copy.bin")
        monkeypatch.chdir(other)

    monkeypatch.chdir(original)
    assert (
        write_bytes_atomic("copy.bin", b"\xff\x00", authorize_path=authorize_output)
        == 2
    )
    assert (original / "copy.bin").read_bytes() == b"\xff\x00"
    assert not (other / "copy.bin").exists()


def test_atomic_binary_output_rejects_invalid_payload_without_replacement(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    destination = tmp_path / "copy.bin"
    destination.write_bytes(b"original")
    for invalid in ("UTF-8", bytearray(b"mutable"), bytes(INPUT_LIMIT + 1)):
        with pytest.raises(ValueError):
            write_bytes_atomic("copy.bin", invalid)
        assert destination.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [destination]

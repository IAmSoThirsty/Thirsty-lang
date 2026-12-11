"""Portable positioned reads preserve file permissions and native byte values."""

import json
import os
import shutil
from contextlib import contextmanager

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.thirsty_lang import js_input
from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.js_input import FILE_CHUNK_MAX_OFFSET, INPUT_LIMIT, read_chunk

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

MODULE = "thirst::file_chunks"
PREFIX = f"{MODULE}.read:"
IMPORT = f'import "{MODULE}" as chunks\n'


def run_host(root, host, program, rules, *, audit_db=None, **expected):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node is required for portable positioned reads")
    source = write(root / "chunks.thirsty", IMPORT + program)
    policy = write(root / "policy.tarl", rules + "when true => DENY\n")
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        source = source.with_suffix(".js")
    audit = ("--audit-db", audit_db, "--require-audit") if audit_db is not None else ()
    launch(
        root,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "reader",
        *audit,
        **expected,
    )
    return source


ALLOW_IMPORT = f'when action == "import" and target == "{MODULE}" => ALLOW\n'
ALLOW_DATA = f'when action == "read" and target == "{PREFIX}data.bin" => ALLOW\n'
ALLOW_PRINT = 'when action == "write" and target == "stdout" => ALLOW\n'


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_streams_larger_than_one_window_without_decoding(tmp_path, host):
    payload = bytes(range(256)) * (INPUT_LIMIT // 256) + b"\x00\xff\x80"
    (tmp_path / "data.bin").write_bytes(payload)
    result = run_host(
        tmp_path,
        host,
        f"""drink mut offset: Int = 0
drink mut part: Bytes = chunks.read("data.bin", offset, {INPUT_LIMIT})
refill (length(part) > 0) {{
    pour length(part)
    pour part[length(part) - 1]
    offset = offset + length(part)
    part = chunks.read("data.bin", offset, {INPUT_LIMIT})
}}
pour offset
pour length(chunks.read("data.bin", {FILE_CHUNK_MAX_OFFSET}, 1))
""",
        ALLOW_IMPORT + ALLOW_DATA + ALLOW_PRINT,
        output=f"{INPUT_LIMIT}\n255\n3\n128\n{len(payload)}\n0\n",
    )
    if host == "run-js":
        manifest = json.loads(result.with_suffix(".manifest.json").read_bytes())
        effects = manifest["build"]["supported_effects"]
        assert {"action": "import", "target": MODULE} in effects
        assert {"action": "read", "target_prefix": PREFIX} in effects


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_offset_and_short_final_chunk_preserve_octets(tmp_path, host):
    (tmp_path / "data.bin").write_bytes(b"\xf0\x00\xff\x80")
    run_host(
        tmp_path,
        host,
        """drink sample: Bytes = chunks.read("data.bin", 1, 20)
pour length(sample)
pour sample[0]
pour sample[1]
pour sample[2]
pour length(chunks.read("data.bin", 4, 1))
""",
        ALLOW_IMPORT + ALLOW_DATA + ALLOW_PRINT,
        output="3\n0\n255\n128\n0\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("allow_import", [True, False])
def test_eof_checks_import_and_read_authority_before_returning(
    tmp_path, host, allow_import
):
    (tmp_path / "data.bin").write_bytes(b"small")
    run_host(
        tmp_path,
        host,
        'spillage { drink sample = chunks.read("data.bin", 150, 1); pour length(sample) }\n'
        'error { pour "denial must not be swallowed" }\n',
        (ALLOW_IMPORT if allow_import else ALLOW_DATA) + ALLOW_PRINT,
        code=2,
        output="",
        error=(
            "Governance denied"
            if host == "run-js"
            else (f"read {PREFIX}data.bin" if allow_import else f"import {MODULE}")
        ),
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_effect_bound_rechecks_every_chunk(tmp_path, host):
    (tmp_path / "data.bin").write_bytes(b"abcd")
    (tmp_path / "other.bin").write_bytes(b"secret")
    allow_other = f'when action == "read" and target == "{PREFIX}other.bin" => ALLOW\n'
    run_host(
        tmp_path,
        host,
        f"""glass load(path: String, offset: Int) -> Bytes effects [read "{PREFIX}data.bin"] {{
    return chunks.read(path, offset, 2)
}}
pour load("data.bin", 2)[0]
pour load("other.bin", 0)
""",
        ALLOW_IMPORT + ALLOW_DATA + allow_other + ALLOW_PRINT,
        code=2,
        output="99\n",
        error="Governance denied"
        if host == "run-js"
        else "effect outside declared bound",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_invalid_ranges_and_nonfiles_are_recoverable_data_errors(tmp_path, host):
    (tmp_path / "data.bin").write_bytes(b"abcdef")
    (tmp_path / "directory").mkdir()
    run_host(
        tmp_path,
        host,
        f"""drink boolean: Any = true
spillage {{ chunks.read("data.bin", -1, 1); pour "unexpected" }}
error {{ pour "negative" }}
spillage {{ chunks.read("data.bin", {FILE_CHUNK_MAX_OFFSET + 1}, 1); pour "unexpected" }}
error {{ pour "too far" }}
spillage {{ chunks.read("data.bin", boolean, 1); pour "unexpected" }}
error {{ pour "wrong type" }}
spillage {{ chunks.read("data.bin", 0, 0); pour "unexpected" }}
error {{ pour "zero limit" }}
spillage {{ chunks.read("data.bin", 0, {INPUT_LIMIT + 1}); pour "unexpected" }}
error {{ pour "too wide" }}
spillage {{ chunks.read("directory", 0, 1); pour "unexpected" }}
error {{ pour "not a file" }}
spillage {{ chunks.read("directory//data.bin", 0, 1); pour "unexpected" }}
error {{ pour "invalid path" }}
""",
        ALLOW_IMPORT
        + ALLOW_DATA
        + ALLOW_PRINT
        + f'when action == "read" and target == "{PREFIX}directory" => ALLOW\n',
        output="negative\ntoo far\nwrong type\nzero limit\ntoo wide\nnot a file\ninvalid path\n",
    )


def test_type_checker_knows_the_arity_and_return_representation():
    _, valid, _ = _check_source(
        IMPORT + 'drink sample: Bytes = chunks.read("x", 1, 4)\n'
    )
    assert not valid
    _, errors, _ = _check_source(
        IMPORT + 'chunks.read("x", 1)\nchunks.read("x", false, 4)\n',
    )
    assert len(errors) == 2


@pytest.mark.parametrize("offset", [1, "01", "+1", "-1", "1e1", "9223372036854775808"])
def test_private_broker_requires_a_canonical_bounded_decimal_offset(offset):
    status, data, _ = exchange(
        dict(
            envelope(ALLOW_IMPORT + ALLOW_DATA, "read-file-chunk"),
            value="data.bin",
            offset=offset,
            limit=1,
        ),
        private_json=True,
    )
    assert status != 0 and data == b""


def test_host_adapter_validates_ranges_before_authorization(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data.bin").write_bytes(b"abcdef")
    authorized = []
    for offset, limit in (
        (True, 1),
        (-1, 1),
        (FILE_CHUNK_MAX_OFFSET + 1, 1),
        (0, True),
        (0, 0),
    ):
        with pytest.raises(ValueError):
            read_chunk("data.bin", offset, limit, authorize_path=authorized.append)
    assert authorized == []
    assert read_chunk("data.bin", 2, 3, authorize_path=authorized.append) == b"cde"
    assert read_chunk("data.bin", 9, 3, authorize_path=authorized.append) == b""
    assert authorized == [str(tmp_path.resolve() / "data.bin")] * 2


def test_small_window_does_not_read_ahead_on_the_held_descriptor(tmp_path, monkeypatch):
    payload = bytes(range(256)) * 256
    (tmp_path / "data.bin").write_bytes(payload)
    monkeypatch.chdir(tmp_path)
    positions = []
    open_input_file = js_input._open_input_file

    @contextmanager
    def observe_position(*args, **kwargs):
        with open_input_file(*args, **kwargs) as stream:
            yield stream
            positions.append(os.lseek(stream.fileno(), 0, os.SEEK_CUR))

    monkeypatch.setattr(js_input, "_open_input_file", observe_position)
    assert read_chunk("data.bin", 17, 1) == payload[17:18]
    assert positions == [18]


def test_host_adapter_never_follows_a_link_installed_after_authorization(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "data.bin"
    backup = tmp_path / "previous.bin"
    secret = tmp_path / "other.bin"
    target.write_bytes(b"initial")
    secret.write_bytes(b"unapproved")

    def replace(path):
        assert path == str(target)
        target.rename(backup)
        try:
            target.symlink_to(secret)
        except OSError:
            pytest.skip("Host does not allow fixture symlinks")

    with pytest.raises((OSError, ValueError)):
        read_chunk(target.name, 0, 1, authorize_path=replace)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_audit_contains_one_read_decision_for_each_window_and_eof(tmp_path, host):
    guest = tmp_path / "guest"
    guest.mkdir()
    (guest / "data.bin").write_bytes(b"abc")
    db = tmp_path / "operator.sqlite3"
    run_host(
        guest,
        host,
        'pour length(chunks.read("data.bin", 0, 2))\n'
        'pour length(chunks.read("data.bin", 2, 2))\n'
        'pour length(chunks.read("data.bin", 3, 2))\n',
        ALLOW_IMPORT + ALLOW_DATA + ALLOW_PRINT,
        audit_db=db,
        output="2\n1\n0\n",
    )
    with TarlAuditArchive(db, create=False) as archive:
        assert archive.verify_chain().valid
        read_condition = ALLOW_DATA.removeprefix("when ").removesuffix(" => ALLOW\n")
        read_decisions = [
            proof
            for proof in archive.query(verdict="ALLOW")
            if proof.matched_condition == read_condition
        ]
        assert len(read_decisions) == 3
        assert all(proof.launch_binding is not None for proof in read_decisions)


def test_reference_path_guard_authorizes_the_held_absolute_name(tmp_path):
    incoming = tmp_path / "data.bin"
    incoming.write_bytes(b"abcd")
    source = write(
        tmp_path / "guarded.thirsty", IMPORT + 'pour chunks.read("data.bin", 2, 1)[0]\n'
    )
    absolute = json.dumps(str(incoming.resolve()))
    policy = write(
        tmp_path / "guarded.tarl",
        ALLOW_IMPORT
        + ALLOW_PRINT
        + f'when action == "read" and target == {absolute} => ALLOW\n'
        + "when true => DENY\n",
    )
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--path-guard-root",
        tmp_path,
        output="99\n",
    )

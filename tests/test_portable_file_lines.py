"""Bounded UTF-8 file lines preserve per-pull authority on both execution hosts."""

import json
import shutil

import pytest

from utf.thirsty_lang.file_lines import read_lines
from utf.thirsty_lang.js_input import CHECK_FILE_LINES

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

MODULE = "thirst::file_lines"
PREFIX = MODULE + ".read:"
IMPORT = f'import "{MODULE}" as files\n'
ALLOW_IMPORT = f'when action == "import" and target == "{MODULE}" => ALLOW\n'
ALLOW_READ = f'when action == "read" and target == "{PREFIX}lines.txt" => ALLOW\n'
ALLOW_PRINT = 'when action == "write" and target == "stdout" => ALLOW\n'
ALLOW = ALLOW_IMPORT + ALLOW_READ + ALLOW_PRINT


def run_host(root, host, program, rules, *options, **expected):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node is required for portable file line streams")
    source = write(root / "lines.thirsty", IMPORT + program)
    policy = write(root / "lines.tarl", rules + "when true => DENY\n")
    artifact = source
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        artifact = source.with_suffix(".js")
    launch(
        root,
        host,
        artifact,
        "--policy",
        policy,
        "--authority",
        "reader",
        "--timeout-seconds",
        45,
        *options,
        **expected,
    )
    return artifact


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_line_framing_handles_split_unicode_crlf_blank_and_final_line(tmp_path, host):
    payload = "\ufeffgo💧\r\n\ncafé\nlast\r".encode()
    (tmp_path / "lines.txt").write_bytes(payload)
    artifact = run_host(
        tmp_path,
        host,
        """import "thirst::collections" as c
drink lines: Unfold[String] = files.read("lines.txt", 3, 32)
drink final = c.decode_utf8(c.bytes([108, 97, 115, 116, 13]))
for line in lines {
    thirsty (line == final) { pour "retained CR" } hydrated { pour line }
}
""",
        ALLOW
        + 'when action == "import" and target == "thirst::collections" => ALLOW\n',
        output="\ufeffgo💧\n\ncafé\nretained CR\n",
    )
    if host == "run-js":
        manifest = json.loads(artifact.with_suffix(".manifest.json").read_bytes())
        assert (
            manifest["build"]["supported_effects"].count(
                {"action": "read", "target_prefix": PREFIX}
            )
            == 1
        )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_each_traversal_starts_at_offset_zero_and_charges_shared_input(tmp_path, host):
    (tmp_path / "lines.txt").write_bytes(b"hi\n")
    run_host(
        tmp_path,
        host,
        """drink lines = files.read("lines.txt", 3, 3)
for line in lines { pour line; break }
for line in lines { pour line; break }
""",
        ALLOW,
        "--max-file-input-bytes",
        6,
        output="hi\nhi\n",
    )
    run_host(
        tmp_path,
        host,
        """drink lines = files.read("lines.txt", 3, 3)
for line in lines { pour line; break }
for line in lines { pour line; break }
""",
        ALLOW,
        "--max-file-input-bytes",
        5,
        code=1,
        output="hi\n",
        error="file input byte limit exceeded",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_creation_and_early_break_avoid_later_demand(tmp_path, host):
    run_host(
        tmp_path,
        host,
        """drink lines = files.read("missing.txt", 3, 20)
pour "created"
""",
        ALLOW_IMPORT + ALLOW_PRINT,
        "--max-file-input-bytes",
        0,
        output="created\n",
    )
    (tmp_path / "lines.txt").write_bytes(b"ok\n\xff\n")
    run_host(
        tmp_path,
        host,
        """drink lines = files.read("lines.txt", 3, 20)
for line in lines { pour line; break }
""",
        ALLOW,
        "--max-file-input-bytes",
        3,
        output="ok\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_invalid_portable_path_is_rejected_during_construction(tmp_path, host):
    run_host(
        tmp_path,
        host,
        """spillage { drink lines = files.read("../forbidden.txt") }
error { pour "invalid path" }
spillage { drink lines = files.read("conin$.txt") }
error { pour "device path" }
""",
        ALLOW_IMPORT + ALLOW_PRINT,
        output="invalid path\ndevice path\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize(
    "data",
    [b"a\n01234\n", b"a\n\xc3\n", b"a\n\xe2\x98"],
    ids=["limit", "malformed", "truncated"],
)
def test_later_data_failure_is_recoverable_without_publishing_bad_line(
    tmp_path, host, data
):
    (tmp_path / "lines.txt").write_bytes(data)
    run_host(
        tmp_path,
        host,
        """drink lines = files.read("lines.txt", 2, 4)
spillage {
    for line in lines { pour line }
}
error { pour "invalid line" }
""",
        ALLOW,
        output="a\ninvalid line\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("restricted", ["creator", "consumer"])
def test_creator_and_consumer_effect_bounds_are_retained(tmp_path, host, restricted):
    (tmp_path / "lines.txt").write_bytes(b"secret\n")
    if restricted == "creator":
        program = """glass create() -> Unfold[String] effects [] {
    return files.read("lines.txt", 8, 20)
}
drink lines = create()
for line in lines { pour line }
"""
    else:
        program = """glass consume(values: Unfold[String]) effects [] {
    for line in values {}
}
consume(files.read("lines.txt", 8, 20))
"""
    denial = "Governance denied" if host == "run-js" else PREFIX + "lines.txt"
    run_host(tmp_path, host, program, ALLOW, code=2, output="", error=denial)


def test_buffered_line_reauthorizes_using_the_original_traversal_root(
    tmp_path, monkeypatch
):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "lines.txt").write_bytes(b"first\nsecond\n")
    (two / "lines.txt").write_bytes(b"different\n")
    monkeypatch.chdir(one)
    checks = []

    def authorize(filename):
        checks.append(filename)
        if len(checks) > 1:
            raise PermissionError("current read authority withdrawn")

    stream = iter(read_lines("lines.txt", 40, 20, authorize_path=authorize))
    assert next(stream) == "first"
    monkeypatch.chdir(two)
    with pytest.raises(PermissionError, match="authority withdrawn"):
        next(stream)
    assert checks == [str(one / "lines.txt")] * 2


def test_private_buffer_check_has_no_file_read_and_still_requires_exact_scope(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    permitted = envelope(ALLOW + "when true => DENY\n", operation=CHECK_FILE_LINES)
    permitted["value"] = "lines.txt"
    # An admission for already-buffered bytes does not open the path.
    code, output, message = exchange(permitted, private_json=True)
    assert (code, output, message) == (0, b"true", "")
    code, output, message = exchange({**permitted, "effects": []}, private_json=True)
    assert (code, output) == (2, b"")
    assert f"read {PREFIX}lines.txt (effect outside declared bound)" in message

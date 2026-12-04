"""Verify guarded in-place text output on the reference host."""

import json
import os
import sys

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import js_input
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.file_output import write_canonical_file

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held regular-file output"
)

_IMPORT = 'import "thirst::fs" as fs\n'


def test_guarded_cli_writes_existing_and_new_files(tmp_path):
    old = write(tmp_path / "outputs" / "old.txt", "long prior contents")
    original_identity = old.stat()
    new = old.parent / "new.txt"
    targets = json.dumps([canonical_path(str(path)) for path in (old, new)])
    policy = write(
        tmp_path / "policy.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        f'when action == "write" and target in {targets} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    source = write(
        tmp_path / "program.thirsty",
        _IMPORT
        + 'pour fs.write_file("outputs/old.txt", "one\\n")\n'
        + 'pour fs.write_file("outputs/new.txt", "two\\n")\n',
    )
    other = tmp_path / "other"
    other.mkdir()
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--path-guard-root",
        other,
        code=2,
        output="",
        error="escapes the allowed root",
    )
    assert old.read_bytes() == b"long prior contents"
    assert not new.exists()
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--path-guard-root",
        old.parent,
        output="4\n4\n",
    )
    assert old.read_bytes() == b"one" + os.linesep.encode("ascii")
    assert new.read_bytes() == b"two" + os.linesep.encode("ascii")
    assert os.path.samestat(old.stat(), original_identity)
    assert set(old.parent.iterdir()) == {old, new}


def test_legacy_write_uses_callers_approved_name_after_cwd_change(
    tmp_path, monkeypatch
):
    approved = write(tmp_path / "initial" / "report.txt", "replace this text")
    unrelated = write(tmp_path / "other" / "report.txt", "keep this text")
    monkeypatch.chdir(approved.parent)
    original = CapabilityBroker.require
    observed = []

    def require(broker, action, target, **context):
        decision = original(broker, action, target, **context)
        if action == "write" and context.get("within_root"):
            observed.append(target)
            monkeypatch.chdir(unrelated.parent)
        return decision

    monkeypatch.setattr(CapabilityBroker, "require", require)
    with _interp() as owner, _interp() as caller:
        callback = _run(
            owner,
            _IMPORT
            + 'glass save() { return fs.write_file("report.txt", "done") }\nsave',
        )
        caller.env.define("save", callback)
        caller.set_path_guard([str(approved.parent)])
        assert _run(caller, "save()") == 4
    assert observed == [canonical_path(str(approved))]
    assert approved.read_bytes() == b"done"
    assert unrelated.read_bytes() == b"keep this text"


def test_held_legacy_writer_refuses_a_link_at_the_selected_name(tmp_path):
    target = write(tmp_path / "report.txt", "keep this text")
    alias = tmp_path / "alias.txt"
    try:
        alias.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    with pytest.raises((ValueError, OSError)):
        write_canonical_file(str(alias.parent.resolve() / alias.name), "ignored")
    assert target.read_bytes() == b"keep this text"
    assert alias.is_symlink()


def test_legacy_writer_checks_the_held_name_before_truncation(tmp_path, monkeypatch):
    target = write(tmp_path / "report.txt", "keep this text")
    selected = canonical_path(str(target))
    original = js_input._check_input_spelling

    def refuse_leaf(fd, expected):
        if str(expected) == selected:
            raise ValueError("Selected file name failed verification")
        original(fd, expected)

    monkeypatch.setattr(js_input, "_check_input_spelling", refuse_leaf)
    with pytest.raises(ValueError, match="failed verification"):
        write_canonical_file(selected, "ignored")
    assert target.read_bytes() == b"keep this text"


def test_legacy_writer_checks_cancellation_before_truncation(tmp_path, monkeypatch):
    target = write(tmp_path / "report.txt", "keep this text")
    selected = canonical_path(str(target))
    original = js_input._check_input_spelling
    cancelled = []
    monkeypatch.chdir(tmp_path)

    with _interp() as host:
        host.set_path_guard([str(tmp_path)])

        def cancel_after_check(fd, expected):
            original(fd, expected)
            if str(expected) == selected:
                cancelled.append(host.cancel())

        monkeypatch.setattr(js_input, "_check_input_spelling", cancel_after_check)
        with pytest.raises(ExecutionStopped):
            _run(host, _IMPORT + 'fs.write_file("report.txt", "changed")\n')

    assert cancelled == [True]
    assert target.read_bytes() == b"keep this text"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux FIFO")
def test_held_legacy_writer_refuses_non_regular_files(tmp_path):
    fifo = tmp_path / "fixture.fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="regular file"):
        write_canonical_file(canonical_path(str(fifo)), "ignored")

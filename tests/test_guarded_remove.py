"""Reference removal uses the exact admitted entry name."""

import json
import os
import sys

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import js_input
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.file_output import remove_canonical_entry
from utf.thirsty_lang.interpreter import GovernanceViolation

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held entry removal profile"
)

IMPORT = 'import "thirst::fs" as fs\n'


def test_cli_removes_exact_file_and_empty_directory(tmp_path):
    root = tmp_path / "outputs"
    target = write(root / "temporary.txt", "disposable fixture")
    empty = root / "empty"
    empty.mkdir()
    absent = root / "missing"
    other = tmp_path / "other"
    other.mkdir()
    source = write(
        tmp_path / "remove.thirsty",
        IMPORT
        + 'pour fs.remove("outputs/temporary.txt")\n'
        + 'pour fs.remove("outputs/empty")\n'
        + 'pour fs.remove("outputs/missing")\n',
    )
    targets = json.dumps(
        [canonical_path(str(path)) for path in (target, empty, absent)]
    )
    policy = write(
        tmp_path / "remove.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        f'when action == "write" and target in {targets} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    args = ("run", source, "--policy", policy, "--path-guard-root")
    launch(tmp_path, *args, other, code=2, output="", error="escapes the allowed root")
    assert target.read_bytes() == b"disposable fixture" and empty.is_dir()
    launch(tmp_path, *args, root, output="True\nTrue\nFalse\n")
    assert root.is_dir() and not list(root.iterdir())


def test_remove_uses_the_callers_approved_name_across_policy_callbacks(
    tmp_path, monkeypatch
):
    target = write(tmp_path / "first" / "entry.txt", "disposable fixture")
    same_name = write(tmp_path / "other" / "entry.txt", "keep this fixture")
    monkeypatch.chdir(target.parent)
    require = CapabilityBroker.require
    seen = []

    def change_cwd(broker, action, destination, **context):
        result = require(broker, action, destination, **context)
        if action == "write" and context.get("within_root"):
            seen.append(destination)
            monkeypatch.chdir(same_name.parent)
        return result

    monkeypatch.setattr(CapabilityBroker, "require", change_cwd)
    with _interp() as owner, _interp() as caller:
        call = _run(
            owner, IMPORT + 'glass discard() { return fs.remove("entry.txt") }\ndiscard'
        )
        caller.env.define("discard", call)
        caller.set_path_guard([str(target.parent)])
        assert _run(caller, "discard()") is True
    assert seen == [canonical_path(str(target))]
    assert not target.exists()
    assert same_name.read_bytes() == b"keep this fixture"


def test_guarded_remove_refuses_alias_and_never_removes_its_target(
    tmp_path, monkeypatch
):
    target = write(tmp_path / "keep.txt", "keep this fixture")
    alias = tmp_path / "link.txt"
    try:
        alias.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    monkeypatch.chdir(tmp_path)
    with _interp() as host:
        host.set_path_guard([str(tmp_path)])
        with pytest.raises(GovernanceViolation):
            _run(host, IMPORT + 'fs.remove("link.txt")\n')
    with pytest.raises((ValueError, OSError)):
        remove_canonical_entry(str(alias.parent.resolve() / alias.name), lambda: None)
    assert alias.is_symlink()
    assert target.read_bytes() == b"keep this fixture"


def test_guarded_remove_refuses_nonempty_directory(tmp_path):
    retained = write(tmp_path / "full" / "keep.txt", "keep this fixture")
    with pytest.raises(OSError):
        remove_canonical_entry(canonical_path(str(retained.parent)), lambda: None)
    assert retained.read_bytes() == b"keep this fixture"


def test_guarded_remove_preserves_directory_qualification(tmp_path, monkeypatch):
    target = write(tmp_path / "keep.txt", "keep this fixture")
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(tmp_path)
    with _interp() as host:
        host.set_path_guard([str(tmp_path)])
        assert _run(host, IMPORT + 'fs.remove("keep.txt/")\n') is False
        with pytest.raises(ValueError, match="requires a named entry"):
            _run(host, 'fs.remove("empty/.")\n')
        assert empty.is_dir()
        assert _run(host, 'fs.remove("empty/")\n') is True
    assert target.read_bytes() == b"keep this fixture"
    assert not empty.exists()


def test_removing_one_hard_link_preserves_the_other_name(tmp_path):
    target = write(tmp_path / "keep.txt", "keep this fixture")
    entry = tmp_path / "disposable.txt"
    os.link(target, entry)
    assert remove_canonical_entry(canonical_path(str(entry)), lambda: None)
    assert not entry.exists()
    assert target.read_bytes() == b"keep this fixture"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux entry identity recheck")
def test_linux_removal_rejects_replacement_detected_before_dispatch(
    tmp_path, monkeypatch
):
    target = write(tmp_path / "entry.txt", "first fixture")
    moved = tmp_path / "moved.txt"
    expected = canonical_path(str(target))
    check_name = js_input._check_input_spelling

    def replace_after_check(fd, path):
        check_name(fd, path)
        if str(path) == expected:
            target.rename(moved)
            write(target, "second fixture")

    monkeypatch.setattr(js_input, "_check_input_spelling", replace_after_check)
    with pytest.raises(ValueError, match="entry changed"):
        remove_canonical_entry(expected, lambda: None)
    assert moved.read_bytes() == b"first fixture"
    assert target.read_bytes() == b"second fixture"


def test_guarded_remove_checks_cancellation_after_final_name(tmp_path, monkeypatch):
    target = write(tmp_path / "keep.txt", "keep this fixture")
    expected = canonical_path(str(target))
    monkeypatch.chdir(tmp_path)
    cancelled = []
    with _interp() as host:
        host.set_path_guard([str(tmp_path)])
        if sys.platform == "win32":
            handle_path = js_input._windows_handle_path

            def cancel_windows(handle):
                name = handle_path(handle)
                if name == expected:
                    cancelled.append(host.cancel())
                return name

            monkeypatch.setattr(js_input, "_windows_handle_path", cancel_windows)
        else:
            check_name = js_input._check_input_spelling

            def cancel_linux(fd, path):
                check_name(fd, path)
                if str(path) == expected:
                    cancelled.append(host.cancel())

            monkeypatch.setattr(js_input, "_check_input_spelling", cancel_linux)
        with pytest.raises(ExecutionStopped):
            _run(host, IMPORT + 'fs.remove("keep.txt")\n')
    assert cancelled == [True]
    assert target.read_bytes() == b"keep this fixture"

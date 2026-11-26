"""Reference reads use the name authorized by the conjunctive path guard."""

import json
import sys

import pytest

from utf.tarl.broker import CapabilityBroker, CapabilityDenied
from utf.tarl.pathguard import PathGuard, canonical_path
from utf.thirsty_lang.js_input import open_canonical_input

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

_IMPORT = 'import "thirst::fs" as fs\n'


@pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held file input profile"
)
def test_cli_guard_authorizes_canonical_target_and_keeps_utf8_limit(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    source = write(root / "count.txt", "Δ")
    canonical = json.dumps(canonical_path(str(source)))
    policy = write(
        tmp_path / "guard.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        f'when action == "read" and target == {canonical} => ALLOW\n'
        "when true => DENY\n",
    )
    program = write(
        tmp_path / "program.thirsty",
        _IMPORT + """spillage { fs.read_file("files/count.txt", 1) }
error { pour "bounded" }
pour fs.read_file("files/count.txt", 2)
""",
    )
    launch(
        tmp_path,
        "run",
        program,
        "--policy",
        policy,
        "--path-guard-root",
        root,
        output="bounded\nΔ\n",
    )


def test_cli_path_guard_denial_is_terminal_and_cannot_be_opted_out(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    write(tmp_path / "other.txt", "unused fixture")
    program = write(
        tmp_path / "program.thirsty",
        _IMPORT + """spillage { fs.read_file("other.txt") }
error { pour "unexpected recovery" }
""",
    )
    policy = write(tmp_path / "guard.tarl", "when true => ALLOW\n")
    launch(
        tmp_path,
        "run",
        program,
        "--policy",
        policy,
        "--path-guard-root",
        root,
        code=2,
        error="escapes the allowed root",
        output="",
    )
    launch(
        tmp_path,
        "run",
        program,
        "--unsafe-core",
        "--path-guard-root",
        root,
        code=1,
        error="cannot be combined",
        output="",
    )


@pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held file input profile"
)
def test_guarded_caller_keeps_one_selected_file_across_policy_callbacks(
    tmp_path, monkeypatch
):
    initial = tmp_path / "initial"
    other = tmp_path / "other"
    initial.mkdir()
    other.mkdir()
    approved = write(initial / "sample.txt", "selected by the caller")
    write(other / "sample.txt", "other test fixture")
    original = CapabilityBroker.require
    observed = []

    def require(broker, action, target, **context):
        decision = original(broker, action, target, **context)
        if action == "read":
            observed.append((target, context.get("within_root")))
            if context.get("within_root"):
                # A host callback changes the working directory before release.
                monkeypatch.chdir(other)
        return decision

    monkeypatch.setattr(CapabilityBroker, "require", require)
    monkeypatch.chdir(initial)
    with _interp() as definer, _interp() as caller:
        read = _run(definer, _IMPORT + "fs.read_file\n")
        caller.set_path_guard([str(tmp_path)])
        caller.env.define("read", read)
        assert _run(caller, 'read("sample.txt")') == "selected by the caller"
    assert ("thirst::fs.read_file:sample.txt", None) in observed
    assert (canonical_path(str(approved)), True) in observed


def test_broker_refuses_a_different_canonical_target_before_policy(
    tmp_path, monkeypatch
):
    first = write(tmp_path / "first.txt", "first")
    second = write(tmp_path / "second.txt", "second")
    broker = CapabilityBroker(None, path_guard=PathGuard([str(tmp_path)]))

    def fail(*args, **kwargs):
        pytest.fail("An alternate name reached policy evaluation")

    monkeypatch.setattr(broker, "require", fail)
    with pytest.raises(CapabilityDenied, match="canonical path changed"):
        broker.require_path(
            "read", str(second), expected_canonical=canonical_path(str(first))
        )


@pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held file input profile"
)
def test_held_open_refuses_a_link_in_the_selected_file_name(tmp_path):
    target = write(tmp_path / "real.txt", "ordinary fixture")
    alias = tmp_path / "alias.txt"
    try:
        alias.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    selected = str(alias.parent.resolve() / alias.name)
    with pytest.raises((OSError, ValueError)):
        with open_canonical_input(selected):
            pytest.fail("A selected link was opened")


def test_guest_file_apis_refuse_descriptor_arguments():
    with _interp() as host:
        for call in ("read_file(0)", 'write_file(1, "unused")'):
            with pytest.raises(TypeError, match="nonempty path string"):
                _run(host, _IMPORT + f"fs.{call}\n")

"""Recursive mkdir authorizes each newly created directory before mutation."""

import json
import sys
from contextlib import contextmanager

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import file_output, js_input
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.interpreter import GovernanceViolation

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held directory creation profile"
)

IMPORT = 'import "thirst::fs" as fs\n'


def test_cli_checks_every_missing_ancestor_before_creating_any(tmp_path):
    root = tmp_path / "outputs"
    root.mkdir()
    parent = root / "new"
    middle = parent / "middle"
    leaf = middle / "leaf"
    source = write(
        tmp_path / "make.thirsty", IMPORT + 'fs.mkdir("outputs/new/middle/leaf")\n'
    )
    policy = tmp_path / "mkdir.tarl"

    def allow(*paths):
        allowed = json.dumps([canonical_path(str(path)) for path in paths])
        policy.write_text(
            'when action == "import" and target == "thirst::fs" => ALLOW\n'
            f'when action == "write" and target in {allowed} => ALLOW\n'
            "when true => DENY\n",
            encoding="utf-8",
        )

    args = ("run", source, "--policy", policy, "--path-guard-root", root)
    allow(leaf, parent)
    launch(tmp_path, *args, code=2, output="", error="Governance denied")
    assert not parent.exists()

    allow(leaf, parent, middle)
    launch(tmp_path, *args, output="True\n")
    assert leaf.is_dir()

    allow(leaf)
    launch(tmp_path, *args, output="True\n")
    assert leaf.is_dir()


def test_guard_cannot_create_a_missing_parent_outside_its_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    leaf = tmp_path / "outside" / "allowed"
    with _interp() as host:
        host.set_path_guard([str(leaf)])
        with pytest.raises(GovernanceViolation, match="escapes the allowed root"):
            _run(host, IMPORT + 'fs.mkdir("outside/allowed")\n')
    assert not leaf.parent.exists()


def test_recursive_mkdir_uses_one_selected_path_across_policy_callbacks(
    tmp_path, monkeypatch
):
    initial, other = tmp_path / "first", tmp_path / "other"
    initial.mkdir()
    other.mkdir()
    monkeypatch.chdir(initial)
    require = CapabilityBroker.require
    seen = []

    def move_working_directory(broker, action, target, **context):
        result = require(broker, action, target, **context)
        if action == "write" and context.get("within_root"):
            seen.append(target)
            monkeypatch.chdir(other)
        return result

    monkeypatch.setattr(CapabilityBroker, "require", move_working_directory)
    with _interp() as owner, _interp() as caller:
        callback = _run(
            owner, IMPORT + 'glass make() { return fs.mkdir("parent/child") }\nmake'
        )
        caller.env.define("make", callback)
        caller.set_path_guard([str(initial)])
        assert _run(caller, "make()") is True
    assert seen == [
        canonical_path(str(initial / "parent" / "child")),
        canonical_path(str(initial / "parent")),
    ]
    assert (initial / "parent" / "child").is_dir()
    assert not (other / "parent").exists()


def test_cancellation_with_a_held_parent_precedes_creation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    original_parent = file_output._parent
    require = CapabilityBroker.require
    parent_name = canonical_path(str(tmp_path / "parent"))
    armed = False

    with _interp() as host:
        host.set_path_guard([str(tmp_path)])

        @contextmanager
        def parent(root, parts):
            with original_parent(root, parts) as held:
                if armed:
                    assert host.cancel()
                yield held

        def arm_on_parent_approval(broker, action, target, **context):
            nonlocal armed
            result = require(broker, action, target, **context)
            if action == "write" and target == parent_name:
                armed = True
            return result

        monkeypatch.setattr(file_output, "_parent", parent)
        monkeypatch.setattr(CapabilityBroker, "require", arm_on_parent_approval)
        with pytest.raises(ExecutionStopped):
            _run(host, IMPORT + 'fs.mkdir("parent/child")\n')
    assert armed
    assert not (tmp_path / "parent").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux parent spelling check")
def test_cancellation_after_linux_name_check_stops_the_next_create(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    parent = tmp_path / "parent"
    parent_name = canonical_path(str(parent))
    original = js_input._check_input_spelling
    cancelled = []

    with _interp() as host:
        host.set_path_guard([str(tmp_path)])

        def cancel_after_check(fd, name):
            original(fd, name)
            if str(name) == parent_name:
                cancelled.append(host.cancel())

        monkeypatch.setattr(js_input, "_check_input_spelling", cancel_after_check)
        with pytest.raises(ExecutionStopped):
            _run(host, IMPORT + 'fs.mkdir("parent/child")\n')
    assert cancelled == [True]
    assert parent.is_dir()
    assert not (parent / "child").exists()

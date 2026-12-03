"""Recursive mkdir authorizes each newly created directory before mutation."""

import json
import shutil
import sys
from contextlib import contextmanager

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import file_output, js_input, js_policy
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.interpreter import GovernanceViolation

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write
from .test_portable_file_metadata import request as node_request

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held directory creation profile"
)

IMPORT = 'import "thirst::fs" as fs\n'
MKDIR = "thirst::fs.mkdir:"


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
    launch(tmp_path, *args, output="")
    assert leaf.is_dir()

    allow(leaf)
    launch(tmp_path, *args, output="")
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


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required")
def test_node_mkdir_checks_all_missing_names_and_is_idempotent(tmp_path):
    (tmp_path / "reports").mkdir()
    parent, middle, leaf = (
        "reports/monthly",
        "reports/monthly/spreadsheets",
        "reports/monthly/spreadsheets/current",
    )
    source = write(
        tmp_path / "create.thirsty",
        IMPORT
        + f'glass create(path: String) -> Bool effects [write "{MKDIR}{parent}", '
        + f'write "{MKDIR}{middle}", write "{MKDIR}{leaf}"] {{ return fs.mkdir(path) }}\n'
        + f'pour create("{leaf}")\n',
    )
    policy = tmp_path / "mkdir.tarl"

    def build_and_run(*directories, code=0):
        allowed = json.dumps([f"{MKDIR}{directory}" for directory in directories])
        policy.write_text(
            'when action == "import" and target == "thirst::fs" => ALLOW\n'
            f'when action == "write" and target in {allowed} => ALLOW\n'
            'when action == "write" and target == "stdout" => ALLOW\n'
            "when true => DENY\n",
            encoding="utf-8",
        )
        launch(tmp_path, "build", source, "--policy", policy)
        launch(
            tmp_path,
            "run-js",
            source.with_suffix(".js"),
            "--policy",
            policy,
            "--authority",
            "reports",
            code=code,
            output="" if code else "True\n",
            error="Governance denied" if code == 2 else None,
        )

    build_and_run(parent, leaf, code=2)
    assert not (tmp_path / parent).exists()
    build_and_run(parent, middle, code=2)
    assert not (tmp_path / parent).exists()
    build_and_run(parent, middle, leaf)
    assert (tmp_path / leaf).is_dir()
    build_and_run(leaf)
    assert (tmp_path / leaf).is_dir()
    manifest = json.loads(source.with_suffix(".manifest.json").read_text("utf-8"))
    assert {"action": "write", "target_prefix": "thirst::fs.mkdir:"} in manifest[
        "build"
    ]["supported_effects"]


def test_node_mkdir_checks_import_and_parent_effect_bound(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    leaf = "monthly/current"
    code, output, error = node_request(
        "make-directory",
        leaf,
        'when action == "write" => ALLOW\nwhen true => DENY',
    )
    assert (code, output) == (2, b"")
    assert "import thirst::fs" in error
    assert not (tmp_path / "monthly").exists()

    leaf_grant = ["write", f"thirst::fs.mkdir:{leaf}"]
    code, output, error = node_request("make-directory", leaf, effects=[leaf_grant])
    assert (code, output) == (2, b"")
    assert "thirst::fs.mkdir:monthly (effect outside declared bound)" in error
    assert not (tmp_path / "monthly").exists()

    code, output, error = node_request(
        "make-directory",
        leaf,
        effects=[leaf_grant, ["write", "thirst::fs.mkdir:monthly"]],
    )
    assert (code, output, error) == (0, b"true", "")
    assert (tmp_path / leaf).is_dir()


def test_node_mkdir_freezes_the_path_before_policy(tmp_path, monkeypatch):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.chdir(first)
    require = CapabilityBroker.require

    def change_directory(broker, action, target, **context):
        result = require(broker, action, target, **context)
        if action == "write":
            monkeypatch.chdir(second)
        return result

    monkeypatch.setattr(CapabilityBroker, "require", change_directory)
    code, output, error = node_request("make-directory", "monthly/current")
    assert (code, output, error) == (0, b"true", "")
    assert (first / "monthly/current").is_dir()
    assert not (second / "monthly").exists()


def test_node_mkdir_checks_expiry_before_creating_from_a_held_parent(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    now = 0
    monkeypatch.setenv("THIRSTY_JS_DEADLINE_NS", "1")
    monkeypatch.setattr(js_policy, "monotonic_ns", lambda: now)
    create = js_policy.create_canonical_directories

    def expire_at_creation(destination, missing, checkpoint):
        nonlocal now
        now = 1
        return create(destination, missing, checkpoint)

    monkeypatch.setattr(js_policy, "create_canonical_directories", expire_at_creation)
    code, output, error = node_request("make-directory", "monthly/current")
    assert (code, output) == (124, b"")
    assert "Node deadline exceeded" in error
    assert not (tmp_path / "monthly").exists()

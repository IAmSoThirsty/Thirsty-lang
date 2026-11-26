"""Bind reference-host metadata operations to their authorized names."""

import json
import os
import sys

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang.js_input import canonical_exists, list_canonical_directory

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held file metadata profile"
)

_IMPORT = 'import "thirst::fs" as fs\n'


def test_guarded_cli_queries_file_and_directory_metadata(tmp_path):
    target = write(tmp_path / "inputs" / "approved.txt", "test fixture")
    paths = [target.parent, target, target.parent / "missing.txt", target / "child"]
    targets = json.dumps([canonical_path(str(path)) for path in paths])
    policy = write(
        tmp_path / "metadata.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        f'when action == "read" and target in {targets} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    source = write(
        tmp_path / "program.thirsty",
        _IMPORT
        + """thirsty (fs.exists("inputs") and fs.exists("inputs/approved.txt")) {
    pour fs.list_dir("inputs")[0]
}
thirsty (fs.exists("inputs/missing.txt") or fs.exists("inputs/approved.txt/child")) {
    pour "unexpected path"
}
""",
    )
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--path-guard-root",
        target.parent,
        output="approved.txt\n",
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


@pytest.mark.parametrize(
    ("call", "name", "result"),
    [
        ('fs.exists("inputs/approved.txt")', "inputs/approved.txt", True),
        ('fs.list_dir("inputs")', "inputs", ["approved.txt"]),
    ],
)
def test_metadata_uses_the_callers_approved_name_after_a_policy_callback(
    tmp_path, monkeypatch, call, name, result
):
    first = tmp_path / "first"
    second = tmp_path / "second"
    write(first / "inputs" / "approved.txt", "test fixture")
    write(second / "inputs" / "other.txt", "other fixture")
    monkeypatch.chdir(first)
    original = CapabilityBroker.require
    observed = []

    def require(broker, action, target, **context):
        decision = original(broker, action, target, **context)
        if action == "read" and context.get("within_root"):
            observed.append(target)
            monkeypatch.chdir(second)
        return decision

    monkeypatch.setattr(CapabilityBroker, "require", require)
    with _interp() as owner, _interp() as caller:
        callback = _run(
            owner, _IMPORT + f"glass inspect() {{ return {call} }}\ninspect"
        )
        caller.env.define("inspect", callback)
        caller.set_path_guard([str(first)])
        assert _run(caller, "inspect()") == result
    assert observed == [canonical_path(str(first / name))]


def test_held_metadata_refuses_links_at_the_selected_name(tmp_path):
    first = write(tmp_path / "first" / "approved.txt", "test fixture")
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(first.parent, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    selected = str(alias.parent.resolve() / alias.name)
    with pytest.raises((ValueError, OSError)):
        canonical_exists(selected)
    with pytest.raises((ValueError, OSError)):
        list_canonical_directory(selected)


def test_directory_stays_held_during_listing(tmp_path, monkeypatch):
    target = write(tmp_path / "inputs" / "approved.txt", "test fixture")
    expected = canonical_path(str(target.parent))
    original = os.listdir

    def observe(path):
        if sys.platform == "linux":
            assert type(path) is int
            assert os.readlink(f"/proc/self/fd/{path}") == expected
        else:
            assert path == expected
            with pytest.raises(OSError) as error:
                target.parent.rename(tmp_path / "moved")
            assert error.value.winerror in {5, 32}
        return original(path)

    with monkeypatch.context() as context:
        context.setattr(os, "listdir", observe)
        assert list_canonical_directory(expected) == [target.name]

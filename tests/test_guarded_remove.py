"""Both governed hosts remove only the exact admitted directory entry."""

import json
import os
import shutil
import sys

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.broker import CapabilityBroker
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import js_input, js_policy
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.file_output import remove_canonical_entry
from utf.thirsty_lang.interpreter import GovernanceViolation
from utf.thirsty_lang.package_manager import content_integrity

from .test_broker_unified_gate import _interp, _run
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held entry removal profile"
)

IMPORT = 'import "thirst::fs" as fs\n'
REMOVE = "thirst::fs.remove:"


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


def node_remove_request(path, *, policy="when true => ALLOW", effects=None):
    request = envelope(policy, "remove-entry")
    request["value"] = path
    if effects is not None:
        request["effects"] = effects
    return exchange(request, private_json=True)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required")
def test_installed_node_removes_only_the_exact_admitted_entries(tmp_path):
    root = tmp_path / "guest"
    disposable = write(root / "remove.txt", "disposable fixture")
    retained = write(root / "retain.txt", "keep this fixture")
    empty = root / "empty"
    empty.mkdir()
    source = write(
        root / "remove.thirsty",
        IMPORT
        + 'pour fs.remove("remove.txt")\n'
        + 'pour fs.remove("empty/")\n'
        + 'pour fs.remove("remove.txt")\n'
        + 'pour fs.remove("retain.txt/")\n',
    )
    allowed = json.dumps(
        [REMOVE + name for name in ("remove.txt", "empty/", "retain.txt/")]
    )
    policy = write(
        root / "remove.tarl",
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        f'when action == "write" and target in {allowed} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    launch(root, "build", source, "--policy", policy)
    archive_path = tmp_path / "operator.sqlite3"
    launch(
        root,
        "run-js",
        source.with_suffix(".js"),
        "--policy",
        policy,
        "--authority",
        "file-owner",
        "--audit-db",
        archive_path,
        "--require-audit",
        output="True\nTrue\nFalse\nFalse\n",
    )
    assert not disposable.exists() and not empty.exists()
    assert retained.read_bytes() == b"keep this fixture"
    manifest = json.loads(source.with_suffix(".manifest.json").read_bytes())
    assert {"action": "write", "target_prefix": REMOVE} in manifest["build"][
        "supported_effects"
    ]
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert archive.verify_chain().valid
        proofs = archive.query(verdict="ALLOW")
        matched = [p for p in proofs if p.matched_condition.endswith(f"in {allowed}")]
        assert len(matched) == 4
        assert all(
            p.launch_binding and p.launch_binding.host == "node" for p in matched
        )


def test_node_remove_checks_explicit_import_target_and_effect_bound(
    tmp_path, monkeypatch
):
    retained = write(tmp_path / "keep.txt", "keep this fixture")
    monkeypatch.chdir(tmp_path)

    status, output, error = node_remove_request(
        retained.name, policy='when action == "write" => ALLOW'
    )
    assert (status, output) == (2, b"")
    assert "import thirst::fs" in error

    status, output, error = node_remove_request(
        retained.name,
        policy='when action == "import" => ALLOW\n'
        'when target == "thirst::fs.write_file_atomic:keep.txt" => ALLOW\n'
        "when true => DENY",
    )
    assert (status, output) == (2, b"")
    assert REMOVE + retained.name in error

    status, output, error = node_remove_request(retained.name, effects=[])
    assert (status, output) == (2, b"")
    assert "effect outside declared bound" in error
    assert retained.read_bytes() == b"keep this fixture"


def test_node_remove_refuses_links_and_nonempty_directories(tmp_path, monkeypatch):
    retained = write(tmp_path / "full" / "keep.txt", "keep this fixture")
    monkeypatch.chdir(tmp_path)
    status, output, error = node_remove_request("full")
    assert status != 0 and output == b"" and "file removal failed" in error
    assert retained.read_bytes() == b"keep this fixture"

    link = tmp_path / "alias.txt"
    try:
        link.symlink_to(retained)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    status, output, error = node_remove_request(link.name)
    assert status != 0 and output == b"" and "file removal failed" in error
    assert link.is_symlink() and retained.read_bytes() == b"keep this fixture"


@pytest.mark.parametrize("path", [".", "folder/..", "folder//", ".thirsty-stage-temp"])
def test_node_remove_requires_one_portable_path(tmp_path, monkeypatch, path):
    monkeypatch.chdir(tmp_path)
    status, output, error = node_remove_request(path)
    assert status != 0 and output == b"" and "Invalid file removal path" in error


def test_node_remove_uses_the_name_fixed_before_policy(tmp_path, monkeypatch):
    original = write(tmp_path / "first" / "keep.txt", "disposable fixture")
    second = write(tmp_path / "second" / "keep.txt", "keep this fixture")
    monkeypatch.chdir(original.parent)
    require = CapabilityBroker.require

    def change_directory(broker, action, target, **context):
        result = require(broker, action, target, **context)
        if action == "write":
            monkeypatch.chdir(second.parent)
        return result

    monkeypatch.setattr(CapabilityBroker, "require", change_directory)
    assert node_remove_request(original.name) == (0, b"true", "")
    assert not original.exists() and second.read_bytes() == b"keep this fixture"


def test_node_remove_checks_deadline_before_dispatch(tmp_path, monkeypatch):
    retained = write(tmp_path / "keep.txt", "keep this fixture")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("THIRSTY_JS_DEADLINE_NS", "1")
    now = 0
    monkeypatch.setattr(js_policy, "monotonic_ns", lambda: now)
    remove = js_policy.remove_canonical_entry

    def expire_before_removal(destination, checkpoint, *, directory_only):
        nonlocal now
        now = 1
        return remove(destination, checkpoint, directory_only=directory_only)

    monkeypatch.setattr(js_policy, "remove_canonical_entry", expire_before_removal)
    status, output, error = node_remove_request(retained.name)
    assert (status, output) == (124, b"")
    assert "Node deadline exceeded" in error
    assert retained.read_bytes() == b"keep this fixture"


@pytest.mark.parametrize("host", ["reference", "node"])
@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_remove_refuses_operator_audit_storage(tmp_path, monkeypatch, host, suffix):
    archive_path = tmp_path / "operator.sqlite3"
    TarlAuditArchive(str(archive_path)).close()
    name = archive_path.name + suffix
    if host == "reference":
        source = write(tmp_path / "remove.thirsty", IMPORT + f'fs.remove("{name}")\n')
        policy = write(tmp_path / "remove.tarl", "when true => ALLOW\n")
        launch(
            tmp_path,
            "run",
            source,
            "--policy",
            policy,
            "--path-guard-root",
            tmp_path,
            "--authority",
            "file-owner",
            "--audit-db",
            archive_path,
            "--require-audit",
            code=2,
            output="",
            error="file removal would remove audit storage",
        )
    else:
        # Exercise the final broker guard directly with the real archive, in
        # addition to the normal CLI requirement that it be outside the guest.
        monkeypatch.chdir(tmp_path)
        digest = content_integrity(b"disposable removal fixture")
        binding = LaunchBinding.new("node", digest, entry=digest, artifact=digest)
        monkeypatch.setenv("THIRSTY_JS_AUDIT_DB", str(archive_path))
        monkeypatch.setenv("THIRSTY_JS_REQUIRE_AUDIT", "1")
        monkeypatch.setenv("THIRSTY_JS_LAUNCH_BINDING", json.dumps(binding.to_dict()))
        status, output, error = node_remove_request(name)
        assert (status, output) == (2, b"")
        assert "file removal would remove audit storage" in error
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert archive.verify_chain().valid
        assert archive.count(verdict="ALLOW") >= 1  # The import precedes the guard.


def test_audited_reference_removal_refuses_a_link_without_explicit_path_guard(tmp_path):
    retained = write(tmp_path / "keep.txt", "keep this fixture")
    link = tmp_path / "alias.txt"
    try:
        link.symlink_to(retained)
    except OSError as exc:
        pytest.skip(f"Symbolic links are unavailable: {exc}")
    source = write(tmp_path / "remove.thirsty", IMPORT + 'fs.remove("alias.txt")\n')
    policy = write(tmp_path / "remove.tarl", "when true => ALLOW\n")
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "file-owner",
        "--audit-db",
        tmp_path / "operator.sqlite3",
        "--require-audit",
        code=1,
        output="",
    )
    assert link.is_symlink() and retained.read_bytes() == b"keep this fixture"


@pytest.mark.parametrize("restore_original", [False, True])
def test_reference_remove_refuses_audit_rebinding_during_authorization(
    tmp_path, monkeypatch, restore_original
):
    monkeypatch.chdir(tmp_path)
    initial_path = tmp_path / "prior.sqlite3"
    new_path = tmp_path / "keep.sqlite3"
    require = CapabilityBroker.require
    with (
        TarlAuditArchive(str(initial_path)) as initial,
        TarlAuditArchive(str(new_path)) as replacement,
        _interp() as host,
    ):
        runtime = host.tarl_runtime
        runtime.set_archive(initial)

        def rebind_after_policy(broker, action, target, **context):
            decision = require(broker, action, target, **context)
            if action == "write":
                runtime.set_archive(replacement)
                if restore_original:
                    runtime.set_archive(initial)
            return decision

        monkeypatch.setattr(CapabilityBroker, "require", rebind_after_policy)
        with pytest.raises(GovernanceViolation, match="audit configuration changed"):
            _run(host, IMPORT + 'fs.remove("keep.sqlite3")\n')

        assert initial_path.is_file() and new_path.is_file()
        assert initial.verify_chain().valid and replacement.verify_chain().valid

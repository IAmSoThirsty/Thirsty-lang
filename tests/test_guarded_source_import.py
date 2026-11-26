"""Local source is opened by the guarded name and checked before evaluation."""

import json
import sys
from contextlib import contextmanager

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import js_input
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.interpreter import GovernanceViolation
from utf.thirsty_lang.module_system import LockedImports
from utf.thirsty_lang.package_manager import PackageManager

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in {"linux", "win32"}, reason="Held source import profile"
)


def _lock_project(project):
    manager = PackageManager(str(project))
    manager.generate_lock()
    assert manager.write_lock()
    return LockedImports(str(project))


@pytest.mark.parametrize("locked", [False, True])
def test_guarded_cli_imports_transitive_source_by_exact_target(tmp_path, locked):
    entry = write(
        tmp_path / "main.thirsty",
        'import "modules/outer.thirsty" as outer\npour outer.value\n',
    )
    outer = write(
        tmp_path / "modules" / "outer.thirsty",
        'import "inner.thirsty" as inner\ndrink value = inner.value + 1\n',
    )
    inner = write(tmp_path / "modules" / "inner.thirsty", "drink value = 41\r\n")
    policy = write(
        tmp_path / "imports.tarl",
        "".join(
            f'when action == "import" and target == {json.dumps(canonical_path(str(p)))} => ALLOW\n'
            for p in (outer, inner)
        )
        + 'when action == "write" and target == "stdout" => ALLOW\n'
        + "when true => DENY\n",
    )
    if locked:
        _lock_project(tmp_path)
    argv = ("run", entry, "--policy", policy, "--path-guard-root", outer.parent)
    if locked:
        argv += ("--locked",)
    notice = "Lockfile verified. Content integrity checks enabled.\n" if locked else ""
    launch(tmp_path, *argv, output=notice + "42\n")


def test_guarded_caller_opens_the_name_accepted_by_its_policy(tmp_path, monkeypatch):
    source = write(tmp_path / "owner" / "target.thirsty", "drink value = 42\n")
    other = write(tmp_path / "caller" / "target.thirsty", "drink value = 99\n")
    approved = canonical_path(str(source))
    observed = []
    opened = []
    original_require = CapabilityBroker.require
    original_open = js_input.open_canonical_input

    def require(broker, action, target, **context):
        result = original_require(broker, action, target, **context)
        if action == "import" and context.get("within_root"):
            observed.append(target)
            monkeypatch.chdir(other.parent)
        return result

    @contextmanager
    def held(name):
        opened.append(name)
        with original_open(name) as stream:
            yield stream

    monkeypatch.setattr(CapabilityBroker, "require", require)
    monkeypatch.setattr(js_input, "open_canonical_input", held)
    with _interp() as owner, _interp() as caller:
        owner.source_directory = source.parent
        caller.source_directory = other.parent
        caller.set_path_guard([str(source.parent)])
        load = _run(
            owner,
            'glass load() { import "target.thirsty" as api\nreturn api.value }\nload',
        )
        caller.env.define("load", load)
        assert _run(caller, "load()") == 42
    assert observed == [approved]
    assert opened == [approved]


def test_guarded_import_checks_captured_source_before_evaluation(tmp_path):
    target = write(tmp_path / "lib.thirsty", "drink value = 42\n")
    locked = _lock_project(tmp_path)
    target.write_bytes(b"drink value = 43\n")
    with _interp() as host:
        host.source_directory = tmp_path
        host.set_locked(locked).set_path_guard([str(tmp_path)])
        with pytest.raises(ImportError, match="integrity check failed"):
            _run(host, 'import "lib.thirsty" as lib\n')
        assert not host.env.has("lib")


def test_disagreeing_guarded_import_locks_refuse_before_open(tmp_path, monkeypatch):
    target = write(tmp_path / "lib.thirsty", "drink value = 42\n")
    first = _lock_project(tmp_path)
    target.write_bytes(b"drink value = 99\n")
    second = _lock_project(tmp_path)

    def unexpected_open(_path):
        pytest.fail("Conflicting lock digests reached the held opener")

    monkeypatch.setattr(js_input, "open_canonical_input", unexpected_open)
    with _interp() as owner, _interp() as caller:
        owner.source_directory = tmp_path
        owner.set_locked(first)
        caller.set_locked(second).set_path_guard([str(tmp_path)])
        load = _run(owner, 'glass load() { import "lib.thirsty" as lib }\nload')
        caller.env.define("load", load)
        with pytest.raises(ImportError, match="locks disagree about source bytes"):
            _run(caller, "load()")


@pytest.mark.parametrize(
    ("operation", "error"),
    [("cancel", ExecutionStopped), ("withdraw", GovernanceViolation)],
)
def test_guarded_import_revalidates_after_lock_callbacks(
    tmp_path, monkeypatch, operation, error
):
    write(tmp_path / "lib.thirsty", "drink value = 42\n")
    locked = _lock_project(tmp_path)
    attempts = []

    def unexpected_open(path):
        attempts.append(path)
        pytest.fail("A cancelled or unauthorized import reached the held opener")

    monkeypatch.setattr(js_input, "open_canonical_input", unexpected_open)
    with _interp() as host:
        host.source_directory = tmp_path
        host.set_path_guard([str(tmp_path)])

        class CallbackLock:
            def source_integrity(self, path):
                digest = locked.source_integrity(path)
                if operation == "cancel":
                    assert host.cancel()
                else:
                    host.set_authority(None)
                return digest

        host.set_locked(CallbackLock())
        with pytest.raises(error):
            _run(host, 'import "lib.thirsty" as lib\n')
        assert not host.env.has("lib")
    assert attempts == []


@pytest.mark.parametrize("invalid_digest", [False, True])
def test_unsupported_guarded_lock_never_opens_a_source(
    tmp_path, monkeypatch, invalid_digest
):
    write(tmp_path / "lib.thirsty", "drink value = 42\n")

    class IncompleteLock:
        def source_integrity(self, _path):
            return None

    def unexpected_open(_path):
        pytest.fail("A misconfigured source lock reached the held opener")

    monkeypatch.setattr(js_input, "open_canonical_input", unexpected_open)
    with _interp() as host:
        host.source_directory = tmp_path
        host.set_path_guard([str(tmp_path)])
        host.set_locked(IncompleteLock() if invalid_digest else object())
        message = "invalid digest" if invalid_digest else "must expose source_integrity"
        with pytest.raises(ImportError, match=message):
            _run(host, 'import "lib.thirsty" as lib\n')

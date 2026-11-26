"""Atomic file publication through the reference and governed Node hosts."""

import io
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.pathguard import canonical_path
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang import file_output, js_policy
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.interpreter import GovernanceViolation
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED

from .test_broker_unified_gate import _interp, _run
from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in ("win32", "linux"), reason="held file publication hosts"
)


def test_staging_preserves_existing_destination_until_publication(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "report.txt"
    target.write_bytes(b"old")
    prepared, finish = Event(), Event()

    def observe():
        prepared.set()
        assert finish.wait(10)

    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(
            file_output.write_file_atomic,
            "report.txt",
            "café 🌊\n",
            before_publish=observe,
        )
        try:
            assert prepared.wait(10)
            assert target.read_bytes() == b"old"
        finally:
            finish.set()
        assert pending.result(timeout=10) == 7
    assert target.read_bytes() == "café 🌊\n".encode()
    assert list(tmp_path.iterdir()) == [target]


def test_cancel_and_failed_sync_preserve_previous_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "report.txt"
    target.write_bytes(b"old")

    def cancelled():
        raise ExecutionStopped("operator requested stop", 1)

    with pytest.raises(ExecutionStopped):
        file_output.write_file_atomic("report.txt", "new", before_publish=cancelled)
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]

    def failed_sync(fd):
        raise OSError("synthetic full device")

    monkeypatch.setattr(file_output.os, "fsync", failed_sync)
    with pytest.raises(OSError, match="synthetic full device"):
        file_output.write_file_atomic("report.txt", "new")
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


def test_competing_creators_do_not_clobber_the_winner(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ready = Barrier(2)
    payloads = ("first" * 6000, "second" * 6600)

    def publish(data):
        try:
            file_output.write_file_atomic(
                "report.txt", data, before_publish=lambda: ready.wait(15)
            )
        except FileExistsError:
            return None
        return data

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(publish, payloads)
    accepted = [value for value in (first, second) if value is not None]
    assert len(accepted) == 1
    assert (tmp_path / "report.txt").read_bytes() == accepted[0].encode()
    assert not list(tmp_path.glob(".thirsty-stage-*"))


@pytest.mark.parametrize("operation", ["deadline", "deny", "path", "size"])
def test_broker_refusals_have_no_file_or_pipe_effect(tmp_path, monkeypatch, operation):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "report.txt"
    target.write_bytes(b"old")
    policy = (
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        'when action == "write" and target == "thirst::fs.write_file_atomic:report.txt" => ALLOW\n'
        "when true => DENY"
    )
    request = {
        "op": "write-file",
        "value": "report.txt",
        "text": "new",
        "authority": "reporter",
        "policy": policy,
    }
    if operation == "deadline":
        monkeypatch.setenv("THIRSTY_JS_DEADLINE_NS", "20")
        time = iter((1, 1, 20))
        monkeypatch.setattr(js_policy, "monotonic_ns", lambda: next(time))
        expected = 124
    elif operation == "deny":
        request["value"] = "unapproved.txt"
        expected = 2
    elif operation == "path":
        request["value"] = "../report.txt"
        expected = GUEST_OPERATION_FAILED
    else:
        request["text"] = "é" * 524_289
        expected = GUEST_OPERATION_FAILED

    reply = io.BytesIO()
    result = js_policy._serve(
        io.BytesIO(json.dumps(request).encode()),
        reply,
        io.StringIO(),
        private_json=True,
    )
    assert result == expected and reply.getvalue() == b""
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


def test_leaf_and_parent_links_refused(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    target = tmp_path / "other"
    target.mkdir()
    outside = target / "report.txt"
    outside.write_bytes(b"old")
    monkeypatch.chdir(root)
    try:
        (root / "link.txt").symlink_to(outside)
        (root / "sub").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Host did not permit the symlink fixture: {error}")
    with pytest.raises((ValueError, OSError)):
        file_output.write_file_atomic("link.txt", "new")
    with pytest.raises((ValueError, OSError)):
        file_output.write_file_atomic("sub/report.txt", "new")
    assert outside.read_bytes() == b"old"
    assert (root / "link.txt").is_symlink()
    assert not list(root.glob(".thirsty-stage-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows case aliases")
def test_mismatched_windows_spelling_does_not_modify_existing_name(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "report.txt"
    target.write_bytes(b"old")
    with pytest.raises(ValueError, match="exact file name"):
        file_output.write_file_atomic("Report.txt", "new")
    assert target.read_bytes() == b"old"


def test_portable_report_write_and_exact_policy(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for file output parity")
    project = tmp_path
    source = write(
        project / "app.thirsty",
        'import "thirst::fs" as fs\n'
        'pour fs.write_file_atomic("results/report.txt", "café 🌊\\n")\n',
    )
    target = write(project / "results" / "report.txt", "old")
    policy = write(
        project / "report.tarl",
        'when authority == "reporter" and action == "import" and target == "thirst::fs" => ALLOW\n'
        'when authority == "reporter" and action == "write" and target == "thirst::fs.write_file_atomic:results/report.txt" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    options = ("--policy", policy, "--authority", "reporter")
    launch(project, "build", source, "--policy", policy)
    artifact = source.with_suffix(".js")
    build = json.loads(
        source.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )["build"]
    assert {
        "action": "write",
        "target_prefix": "thirst::fs.write_file_atomic:",
    } in build["supported_effects"]
    for host, program in (("run", source), ("run-js", artifact)):
        target.write_bytes(b"old")
        launch(project, host, program, *options, output="7\n")
        assert target.read_bytes() == "café 🌊\n".encode()
        assert list(target.parent.iterdir()) == [target]

    policy.write_text(
        'when action == "import" and target == "thirst::fs" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
        encoding="utf-8",
    )
    launch(project, "build", source, "--policy", policy)
    for host, program in (("run", source), ("run-js", artifact)):
        target.write_bytes(b"previous")
        launch(
            project,
            host,
            program,
            *options,
            code=2,
            output="",
            error="governance denied",
        )
        assert target.read_bytes() == b"previous"
        assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("guarded", [False, True])
def test_reference_keeps_one_output_destination_across_policy_callbacks(
    tmp_path, monkeypatch, guarded
):
    destination = write(tmp_path / "initial" / "report.txt", "old")
    unrelated = write(tmp_path / "other" / "report.txt", "leave alone")
    monkeypatch.chdir(destination.parent)
    require = CapabilityBroker.require
    checks = []

    def change_directory(broker, action, target, **context):
        decision = require(broker, action, target, **context)
        if action == "write":
            checks.append((target, context.get("within_root")))
            monkeypatch.chdir(unrelated.parent)
        return decision

    monkeypatch.setattr(CapabilityBroker, "require", change_directory)
    with _interp() as host:
        if guarded:
            host.set_path_guard([str(tmp_path)])
        assert (
            _run(
                host,
                'import "thirst::fs" as fs\nfs.write_file_atomic("report.txt", "new")\n',
            )
            == 3
        )
    target = (
        (canonical_path(str(destination)), True)
        if guarded
        else ("thirst::fs.write_file_atomic:report.txt", None)
    )
    assert checks == [target, target]
    assert destination.read_bytes() == b"new"
    assert unrelated.read_bytes() == b"leave alone"
    assert list(destination.parent.iterdir()) == [destination]


def test_reference_reauthorizes_guarded_publication_after_staging(
    tmp_path, monkeypatch
):
    target = write(tmp_path / "report.txt", "old")
    monkeypatch.chdir(tmp_path)
    denied = TarlRuntime(PolicyParser.parse("when true => DENY"))
    fsync = file_output.os.fsync
    try:
        with _interp() as host:
            host.set_path_guard([str(tmp_path)])

            def deny_after_staging(fd):
                fsync(fd)
                assert target.read_bytes() == b"old"
                host.attach_tarl(denied)

            monkeypatch.setattr(file_output.os, "fsync", deny_after_staging)
            with pytest.raises(GovernanceViolation):
                _run(
                    host,
                    'import "thirst::fs" as fs\n'
                    'spillage { fs.write_file_atomic("report.txt", "new") }\n'
                    'error { pour "unexpected recovery" }\n',
                )
    finally:
        denied.shutdown()
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


def test_reference_cancellation_at_publish_is_terminal(tmp_path, monkeypatch):
    from utf.thirsty_lang.cli import _check_source
    from utf.thirsty_lang.interpreter import Interpreter

    monkeypatch.chdir(tmp_path)
    target = tmp_path / "record.txt"
    target.write_bytes(b"old")
    program, diagnostics, _ = _check_source(
        'import "thirst::fs" as fs\n'
        'spillage { fs.write_file_atomic("record.txt", "new") } error { pour "recovered" }\n'
    )
    assert not diagnostics
    runtime = TarlRuntime(PolicyParser.parse("when true => ALLOW"))
    try:
        with Interpreter() as machine:
            machine.attach_tarl(runtime).set_authority("writer")

            def cancel(_fd):
                assert machine.cancel()

            monkeypatch.setattr(file_output.os, "fsync", cancel)
            with pytest.raises(ExecutionStopped):
                machine.interpret(program)
    finally:
        runtime.shutdown()
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux directory handle movement")
def test_moved_output_directory_is_refused_before_publication(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "output"
    output.mkdir()
    target = output / "report.txt"
    target.write_bytes(b"old")
    moved = tmp_path / "moved"
    with pytest.raises(ValueError, match="directory moved"):
        file_output.write_file_atomic(
            "output/report.txt", "new", before_publish=lambda: output.rename(moved)
        )
    assert (moved / target.name).read_bytes() == b"old"
    assert not list(moved.glob(".thirsty-stage-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows directory sharing flags")
def test_windows_atomic_publication_pins_the_directory_chain(tmp_path, monkeypatch):
    target = write(tmp_path / "outer" / "inner" / "report.txt", "old")
    monkeypatch.chdir(tmp_path)

    def before_publish():
        for directory in (target.parent, target.parent.parent):
            with pytest.raises(OSError) as error:
                directory.rename(tmp_path / "moved")
            assert error.value.winerror in {5, 32}

    assert (
        file_output.write_file_atomic(
            "outer/inner/report.txt", "new", before_publish=before_publish
        )
        == 3
    )
    assert target.read_bytes() == b"new"
    assert list(target.parent.iterdir()) == [target]


def test_pure_program_cannot_publish_through_an_alias(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for file output parity")
    source = write(
        tmp_path / "app.thirsty",
        'module app: pure\nimport "thirst::fs" as fs\n'
        'drink publish = fs.write_file_atomic\npublish("report.txt", "new")\n',
    )
    target = write(tmp_path / "report.txt", "old")
    policy = write(tmp_path / "fs.tarl", "when true => ALLOW\n")
    launch(tmp_path, "build", source, "--policy", policy)
    for host, program in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "writer",
            code=1,
            output="",
        )
        assert target.read_bytes() == b"old"
        assert not list(tmp_path.glob(".thirsty-stage-*"))

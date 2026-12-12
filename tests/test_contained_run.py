"""Verify actual Windows job limits and both supervised Thirsty-Lang hosts."""

import ctypes
import json
import mmap
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

import pytest

from utf.thirsty_lang import contained_run

from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows job objects")

_MIB = 1024**2
_PYTHON = getattr(sys, "_base_executable", None) or sys.executable

_INPUT_OUTPUT_POLICY = (
    'when action == "read" and target == "stdin" => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


def _contained_fixture(program, *args, memory=None, seconds=12):
    return contained_run._run_windows_job(
        [_PYTHON, "-I", "-B", "-S", str(program), *map(str, args)],
        memory_bytes=memory,
        deadline=monotonic() + seconds,
    )


def test_windows_job_caps_parent_and_child_committed_memory_together(tmp_path):
    program = write(
        tmp_path / "allocation.py",
        """import json, pathlib, subprocess, sys

size = 64 * 1024 ** 2
if sys.argv[1] == "leaf":
    try:
        allocation = bytearray(size)
    except MemoryError:
        raise SystemExit(42)
    raise SystemExit(0)
held = bytearray(size)
assert len(held) == size
leaf = subprocess.run([sys.executable, "-I", "-B", "-S", __file__, "leaf"], timeout=12)
assert len(held) == size
pathlib.Path(sys.argv[2]).write_text(json.dumps(leaf.returncode), encoding="utf-8")
""",
    )
    for budget, expected in ((224 * _MIB, 0), (112 * _MIB, 42)):
        record = tmp_path / f"allocation-{budget}.json"
        assert _contained_fixture(program, "parent", record, memory=budget) == 0
        assert json.loads(record.read_text(encoding="utf-8")) == expected


def _windows_wait_api():
    from ctypes import wintypes as w

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    api.OpenProcess.restype = w.HANDLE
    api.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    api.WaitForSingleObject.restype = w.DWORD
    api.CloseHandle.argtypes = [w.HANDLE]
    api.CloseHandle.restype = w.BOOL
    return api


def _assert_process_finished(pid):
    api = _windows_wait_api()
    handle = api.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        assert ctypes.get_last_error() == 87  # No process with this PID.
        return
    try:
        assert api.WaitForSingleObject(handle, 3000) == 0
    finally:
        api.CloseHandle(handle)


@pytest.mark.parametrize("finish", ["leader-exit", "deadline"])
def test_windows_job_retires_descendant_when_supervisor_finishes(tmp_path, finish):
    record = tmp_path / "processes.json"
    program = write(
        tmp_path / "process family.py",
        """import json, os, pathlib, subprocess, sys, time

leaf = subprocess.Popen([sys.executable, "-I", "-B", "-S", "-c", "import time; time.sleep(60)"])
pathlib.Path(sys.argv[2]).write_text(json.dumps([os.getpid(), leaf.pid]), encoding="utf-8")
if sys.argv[1] == "leader-exit":
    raise SystemExit(73)
time.sleep(60)
""",
    )
    if finish == "leader-exit":
        assert _contained_fixture(program, finish, record) == 73
    else:
        with pytest.raises(contained_run.ProcessDeadlineExceeded, match="wall deadline"):
            _contained_fixture(program, finish, record, seconds=8)
    for pid in json.loads(record.read_text(encoding="utf-8")):
        _assert_process_finished(pid)


def test_windows_releases_job_when_supervisor_is_terminated(tmp_path):
    child = write(
        tmp_path / "job member.py",
        """import os, time

print(os.getpid(), flush=True)
time.sleep(60)
""",
    )
    bootstrap = write(
        tmp_path / "job supervisor.py",
        """import json, sys

sys.path[:0] = json.loads(sys.argv[1])
from utf.thirsty_lang.contained_run import _run_windows_job

raise SystemExit(_run_windows_job(
    [sys.executable, "-I", "-B", "-S", sys.argv[2]],
    memory_bytes=None,
    deadline=None,
))
""",
    )
    with (
        subprocess.Popen(
            [_PYTHON, "-I", "-B", "-S", bootstrap, json.dumps(sys.path), child],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as owner,
        ThreadPoolExecutor(max_workers=1) as reader,
    ):
        api = _windows_wait_api()
        assert owner.stdout is not None
        try:
            line = reader.submit(owner.stdout.readline).result(timeout=25)
            assert line.strip().isdigit() and owner.poll() is None
            job_member = api.OpenProcess(0x00100000, False, int(line))
            assert job_member, ctypes.get_last_error()
            try:
                owner.kill()
                owner.wait(timeout=10)
                assert api.WaitForSingleObject(job_member, 5000) == 0
            finally:
                api.CloseHandle(job_member)
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=10)


def test_expired_observation_rejects_a_real_child_exit_status():
    with subprocess.Popen(
        [_PYTHON, "-I", "-B", "-S", "-c", "import sys; sys.stdin.buffer.read(); sys.exit(37)"],
        stdin=subprocess.PIPE,
    ) as child:
        api = _windows_wait_api()
        process = api.OpenProcess(0x00101000, False, child.pid)
        try:
            assert process, ctypes.get_last_error()
            child.communicate(b"", timeout=15)
            assert child.returncode == 37
            status_api = contained_run._process_api()
            assert contained_run._observed_exit_status(status_api, process, monotonic() + 5) == 37
            with pytest.raises(contained_run.ProcessDeadlineExceeded, match="wall deadline"):
                contained_run._observed_exit_status(status_api, process, monotonic() - 1)
        finally:
            if process:
                api.CloseHandle(process)
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def _entrypoint(root, variant, text, policy):
    root.mkdir(parents=True)
    program = write(root / "program with spaces.thirsty", text)
    rules = write(root / "console policy.tarl", policy)
    if variant == "run-js":
        if shutil.which("node") is None:
            pytest.skip("Node is required for this host")
        launch(root, "build", program, "--policy", rules)
        program = program.with_suffix(".js")
    runner = [sys.executable, "-I", "-B", "-X", "utf8", "-m", "utf.thirsty_lang.cli"]
    arguments = [variant, str(program), "--policy", str(rules), "--authority", "process-operator"]
    return runner, arguments


@pytest.mark.parametrize("variant", ["run", "run-js"])
def test_contained_host_preserves_governed_unicode_io(tmp_path, variant):
    root = tmp_path / "input fixture"
    runner, arguments = _entrypoint(
        root, variant, 'drink mut value: String = ""\nsip value\npour value\n', _INPUT_OUTPUT_POLICY,
    )
    value = "Caf\u00e9 \U0001f31f".encode("utf-8")
    result = subprocess.run(
        [
            *runner, "contain", "--memory-bytes", str(512 * _MIB),
            "--wall-seconds", "45", "--", *arguments,
        ],
        cwd=root, input=value + b"\n", capture_output=True, timeout=85,
    )
    assert (result.returncode, result.stdout.splitlines()) == (0, [value]), result.stderr


@pytest.mark.parametrize("variant", ["run", "run-js"])
def test_contained_host_inherits_policy_denial_and_status(tmp_path, variant):
    root = tmp_path / "policy fixture"
    runner, arguments = _entrypoint(root, variant, 'pour "denied"\n', "when true => DENY\n")
    result = subprocess.run(
        [*runner, "contain", "--memory-bytes", str(512 * _MIB), *arguments],
        cwd=root, capture_output=True, timeout=65,
    )
    assert (result.returncode, result.stdout) == (2, b""), result.stderr
    assert b"denied" in result.stderr.lower()


@pytest.mark.parametrize("variant", ["run", "run-js"])
def test_contained_host_deadline_terminates_blocked_stdin(tmp_path, variant):
    root = tmp_path / "blocked input fixture"
    runner, arguments = _entrypoint(
        root, variant, 'pour "ready"\ndrink mut value: String = ""\nsip value\npour value\n',
        _INPUT_OUTPUT_POLICY,
    )
    with subprocess.Popen(
        [*runner, "contain", "--wall-seconds", "25", *arguments],
        cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as process:
        try:
            status = process.wait(timeout=60)
            stdout, stderr = process.communicate(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    assert (status, stdout.splitlines()) == (124, [b"ready"]), stderr
    assert b"containment wall deadline exceeded" in stderr


@pytest.mark.parametrize(
    ("arguments", "memory_bytes", "wall_seconds", "expected"),
    [
        (["build"], mmap.PAGESIZE, None, "run or run-js"),
        (["run"], None, None, "Choose"),
        (["run"], mmap.PAGESIZE - 1, None, "one system page"),
        (["run"], 1 << 128, None, "SIZE_T"),
        (["run"], None, 0, "positive and finite"),
        (["run"], None, float("inf"), "positive and finite"),
    ],
)
def test_invalid_containment_request_fails_before_launch(arguments, memory_bytes, wall_seconds, expected):
    with pytest.raises(ValueError, match=expected):
        contained_run.run_contained(arguments, memory_bytes=memory_bytes, wall_seconds=wall_seconds)

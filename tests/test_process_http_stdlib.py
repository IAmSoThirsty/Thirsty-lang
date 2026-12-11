"""Explicit HTTP/process failures and limits, with loopback or direct children only."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utf.thirsty_lang import module_system as ms


@pytest.fixture
def http_server():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/target")
                self.end_headers()
                return
            if self.path == "/missing":
                self.send_error(404)
                return
            data = b"x" * 32 if self.path == "/large" else b"hello"
            if self.path == "/invalid":
                data = b"\xff"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            body = json.dumps(
                {
                    "method": self.command,
                    "body": data.decode("utf-8"),
                    "content_type": self.headers.get("Content-Type"),
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_PUT = do_POST
        do_DELETE = do_GET

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(
        target=lambda: server.serve_forever(poll_interval=0.01), daemon=True
    )
    worker.start()
    yield f"http://127.0.0.1:{server.server_port}", requests
    server.shutdown()
    server.server_close()
    worker.join(timeout=1)


def test_http_real_success_and_false_json_payloads(http_server):
    url, _ = http_server
    http = ms.STDLIB_MODULES["thirst::http"]()
    assert http["get"](url, 1, 5) == "hello"
    assert http["delete"](url, 1, 5) == "hello"
    for value in (False, 0, [], {}, "", None):
        for method in ("post", "put"):
            response = json.loads(http[method](url, value, 1, 1024))
            assert response["method"] == method.upper()
            assert response["body"] == ("" if value is None else json.dumps(value))
            assert response["content_type"] == "application/json; charset=utf-8"


def test_http_limit_status_redirect_and_decoding_failures(http_server):
    url, requests = http_server
    http = ms.STDLIB_MODULES["thirst::http"]()
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        http["get"](url + "/large", 1, 4)
    with pytest.raises(urllib.error.HTTPError) as missing:
        http["get"](url + "/missing")
    assert missing.value.code == 404
    with pytest.raises(urllib.error.HTTPError) as redirect:
        http["get"](url + "/redirect")
    assert redirect.value.code == 302
    assert "/target" not in requests
    with pytest.raises(UnicodeDecodeError):
        http["get"](url + "/invalid")


@pytest.mark.parametrize(
    "url",
    [
        "file:///private.txt",
        "ftp://127.0.0.1/file",
        "data:text/plain,secret",
        "/relative",
        "http://",
        "http://user:pass@127.0.0.1",
        1,
    ],
)
def test_http_rejects_non_http_and_embedded_credentials_before_transport(
    url, monkeypatch
):
    import urllib.request

    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *args: pytest.fail("transport created")
    )
    with pytest.raises((TypeError, ValueError)):
        ms.STDLIB_MODULES["thirst::http"]()["get"](url)


def test_http_argument_budgets_and_transport_timeout(monkeypatch):
    import urllib.request

    http = ms.STDLIB_MODULES["thirst::http"]()
    for timeout in (0, 61, True, float("nan"), "1"):
        with pytest.raises(ValueError):
            http["get"]("http://127.0.0.1", timeout)
    for maximum in (-1, True, 67108865):
        with pytest.raises(ValueError):
            http["get"]("http://127.0.0.1", 1, maximum)
    with pytest.raises(ValueError, match="request body"):
        http["post"]("http://127.0.0.1", "x" * 1048577)

    def timeout(*args, **kwargs):
        raise TimeoutError("transport timed out")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", timeout)
    with pytest.raises(TimeoutError):
        http["get"]("http://127.0.0.1")


@pytest.mark.parametrize(
    ("platform", "expected_flags"),
    [("linux", 0), ("darwin", 0), ("win32", 0x12345678)],
)
def test_process_creation_flags_are_platform_guarded(
    monkeypatch, platform, expected_flags
):
    class LaunchCaptured(Exception):
        pass

    launches = []

    def windows_only_attribute(name):
        if name != "CREATE_NO_WINDOW":
            raise AttributeError(name)
        assert platform == "win32", "Windows-only subprocess attribute resolved"
        return 0x12345678

    def launch(command, **kwargs):
        launches.append((command, kwargs["creationflags"], kwargs["start_new_session"]))
        # Stop before platform-specific pipe handling or launching a real child.
        raise LaunchCaptured

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "which", lambda executable: executable)
        patch.setattr(subprocess, "Popen", launch)
        patch.delattr(subprocess, "CREATE_NO_WINDOW", raising=False)
        patch.setattr(subprocess, "__getattr__", windows_only_attribute, raising=False)
        patch.setattr(sys, "platform", platform)
        with pytest.raises(LaunchCaptured):
            ms.STDLIB_MODULES["thirst::process"]()["run"](["python", "-V"])

    actual_flags = expected_flags | 0x4 if platform == "win32" else expected_flags
    assert launches == [(["python", "-V"], actual_flags, platform != "win32")]


def test_process_argv_is_literal_and_output_is_real():
    process = ms.STDLIB_MODULES["thirst::process"]()
    argument = "; echo unwanted && exit 9 | shell-meta"
    result = process["run"](
        [sys.executable, "-c", "import sys; print(sys.argv[1])", argument]
    )
    assert result == argument + "\n"
    assert (
        process["run"](
            [
                sys.executable,
                "-u",
                "-c",
                "import sys; print('out'); sys.stderr.write('err')",
            ]
        )
        == "out\nerr"
    )
    with pytest.raises(FileNotFoundError):
        process["run"](["thirsty-nonexistent-executable-unique-0754"])


def test_process_nonzero_exit_and_invalid_utf8_are_errors():
    process = ms.STDLIB_MODULES["thirst::process"]()
    with pytest.raises(subprocess.CalledProcessError) as failure:
        process["run"](
            [sys.executable, "-c", "import sys; print('failed'); sys.exit(7)"]
        )
    assert failure.value.returncode == 7
    assert failure.value.output == ("failed" + os.linesep).encode()
    with pytest.raises(UnicodeDecodeError):
        process["run"](
            [sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes([255]))"]
        )


def test_process_timeout_and_output_overflow_reap_direct_child(monkeypatch):
    original = subprocess.Popen
    children = []

    def launch(*args, **kwargs):
        assert kwargs["shell"] is False
        child = original(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    process = ms.STDLIB_MODULES["thirst::process"]()
    with pytest.raises(subprocess.TimeoutExpired):
        process["run"]([sys.executable, "-c", "import time; time.sleep(10)"], 0.05)
    assert children[-1].poll() is not None
    # Allow slow host startup so these cases reach their output-limit checks.
    # The independent 50 ms deadline assertion above remains unchanged.
    with pytest.raises(ValueError, match="output exceeds"):
        process["run"](
            [
                sys.executable,
                "-u",
                "-c",
                "import time; print('x' * 4096); time.sleep(10)",
            ],
            10,
            32,
        )
    assert children[-1].poll() is not None
    assert process["run"]([sys.executable, "-c", "pass"], 10, 0) == ""


@pytest.fixture
def process_descendant(tmp_path):
    ready = tmp_path / "descendant-ready"
    release = tmp_path / "descendant-release"
    completed = tmp_path / "descendant-completed"
    source = (
        "from pathlib import Path\n"
        "import sys, time\n"
        "ready, release, completed = map(Path, sys.argv[1:])\n"
        "deadline = time.monotonic() + 30\n"
        "ready.touch(exist_ok=False)\n"
        "while time.monotonic() < deadline:\n"
        "    if release.exists():\n"
        "        completed.touch(exist_ok=False)\n"
        "        break\n"
        "    time.sleep(0.01)\n"
    )
    yield source, ready, release, completed
    release.touch()


def _assert_descendant_cannot_continue(release, completed):
    release.touch()
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline and not completed.exists():
        time.sleep(0.01)
    assert not completed.exists()


@pytest.mark.parametrize("outcome", ["success", "nonzero status", "overflow"])
def test_process_cleanup_stops_descendant_after_leader_exits(
    process_descendant, outcome
):
    descendant, ready, release, completed = process_descendant
    source = (
        "from pathlib import Path\n"
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-I', '-B', '-c', {descendant!r}, *sys.argv[1:]])\n"
        "deadline = time.monotonic() + 8\n"
        "while not Path(sys.argv[1]).exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.01)\n"
        "assert Path(sys.argv[1]).exists()\n"
        f"print({'x' * 128 if outcome == 'overflow' else 'result'!r}, flush=True)\n"
        f"raise SystemExit({7 if outcome == 'nonzero status' else 0})\n"
    )
    argv = [
        sys.executable,
        "-I",
        "-B",
        "-c",
        source,
        str(ready),
        str(release),
        str(completed),
    ]
    run = ms.STDLIB_MODULES["thirst::process"]()["run"]
    if outcome == "nonzero status":
        with pytest.raises(subprocess.CalledProcessError) as stopped:
            run(argv, 10, 32)
        assert stopped.value.returncode == 7
        assert stopped.value.output == ("result" + os.linesep).encode()
    elif outcome == "overflow":
        with pytest.raises(ValueError, match="output exceeds"):
            run(argv, 10, 32)
    else:
        assert run(argv, 10, 32) == "result\n"
    assert ready.exists()
    _assert_descendant_cannot_continue(release, completed)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object assignment")
def test_process_stays_suspended_when_job_assignment_fails(tmp_path, monkeypatch):
    launched = tmp_path / "launched"
    processes = []
    launch = subprocess.Popen

    def track(*args, **kwargs):
        child = launch(*args, **kwargs)
        processes.append(child)
        return child

    def refuse_assignment(pid):
        assert processes[0].pid == pid
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline and not launched.exists():
            time.sleep(0.01)
        assert not launched.exists(), "the executable ran before the job was assigned"
        raise OSError("job assignment refused")

    monkeypatch.setattr(subprocess, "Popen", track)
    monkeypatch.setattr(ms.process_lifecycle, "assign_windows_job", refuse_assignment)
    source = "from pathlib import Path; import sys; Path(sys.argv[1]).touch()"
    with pytest.raises(OSError, match="job assignment refused"):
        ms.STDLIB_MODULES["thirst::process"]()["run"](
            [sys.executable, "-I", "-B", "-c", source, str(launched)]
        )
    assert len(processes) == 1
    assert processes[0].returncode is not None
    assert not launched.exists()


@pytest.mark.parametrize("reason", ["cancelled", "deadline exceeded"])
def test_governed_process_stop_terminates_family(
    process_descendant, monkeypatch, reason
):
    from pathlib import Path

    from utf.tarl.core import PolicyParser
    from utf.tarl.runtime import TarlRuntime
    from utf.thirsty_lang.execution import ExecutionLimits, ExecutionStopped
    from utf.thirsty_lang.interpreter import Interpreter
    from utf.thirsty_lang.lexer import Lexer
    from utf.thirsty_lang.parser import Parser

    descendant, ready, release, completed = process_descendant
    child_source = (
        "import subprocess, sys\n"
        f"subprocess.run([sys.executable, '-I', '-B', '-c', {descendant!r}, *sys.argv[1:]], "
        "check=True)\n"
    )
    argv = [
        Path(sys.executable).as_posix(),
        "-I",
        "-B",
        "-c",
        child_source,
        ready.as_posix(),
        release.as_posix(),
        completed.as_posix(),
    ]
    lexer = Lexer(
        'module child_probe: governed\nimport "thirst::process" as child\n'
        f"child.run({json.dumps(argv)}, 20, 0)\n"
    )
    parser = Parser(lexer.lex())
    program = parser.parse()
    assert not lexer.errors and not parser.errors

    launch = subprocess.Popen
    children = []

    def track_child(*args, **kwargs):
        process = launch(*args, **kwargs)
        children.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", track_child)
    runtime = TarlRuntime(
        PolicyParser.parse(
            "policy process_test\n"
            'when action == "import" and authority == "test_operator" => ALLOW\n'
            'when action == "execute" and authority == "test_operator" => ALLOW\n'
            "when true => DENY\n"
        )
    )
    interpreter = Interpreter(
        execution_limits=ExecutionLimits(
            timeout_seconds=5 if reason == "deadline exceeded" else 15
        )
    )
    interpreter.attach_tarl(runtime)
    interpreter.set_authority("test_operator")
    outcomes = []

    def execute():
        try:
            outcomes.append(interpreter.interpret(program))
        except BaseException as error:
            outcomes.append(error)

    worker = threading.Thread(target=execute)
    worker.start()
    try:
        ready_deadline = time.monotonic() + 7
        while (
            not ready.exists()
            and worker.is_alive()
            and time.monotonic() < ready_deadline
        ):
            time.sleep(0.005)
        assert ready.exists(), outcomes
        assert len(children) == 1
        assert children[0].poll() is None
        if reason == "cancelled":
            assert interpreter.cancel() is True
        worker.join(8 if reason == "deadline exceeded" else 3)
        assert not worker.is_alive(), (
            "the interpreter is still waiting for the stopped child"
        )
        assert len(outcomes) == 1
        assert isinstance(outcomes[0], ExecutionStopped)
        assert outcomes[0].reason == reason
        assert children[0].returncode is not None
        _assert_descendant_cannot_continue(release, completed)
        assert interpreter.cancel() is False
        assert interpreter.interpret(Parser(Lexer("42").lex()).parse()) == 42
    finally:
        release.touch()
        worker.join(22)
        if not worker.is_alive():
            interpreter.close()


def test_process_rejects_implicit_shell_and_invalid_arguments(monkeypatch):
    process = ms.STDLIB_MODULES["thirst::process"]()
    monkeypatch.setattr(
        subprocess, "Popen", lambda *args, **kwargs: pytest.fail("process started")
    )
    for argv in (
        "echo old syntax",
        [],
        [1],
        [""],
        ["tool", "nul\x00value"],
        ["x"] * 1025,
    ):
        with pytest.raises(TypeError):
            process["run"](argv)
    with pytest.raises(ValueError):
        process["run"](["x" * 1048577])
    for timeout in (0, -1, 61, True, float("nan")):
        with pytest.raises(ValueError):
            process["run"]([sys.executable], timeout)
    for maximum in (-1, True, 67108865):
        with pytest.raises(ValueError):
            process["run"]([sys.executable], 1, maximum)
    with pytest.raises(TypeError):
        process["exit"](True)


@pytest.mark.skipif(os.name != "nt", reason="Windows batch execution rule")
def test_windows_batch_file_requires_explicit_shell(tmp_path):
    command = tmp_path / "command.cmd"
    command.write_text("echo this must not execute", encoding="utf-8")
    with pytest.raises(ValueError, match="implicit shell"):
        ms.STDLIB_MODULES["thirst::process"]()["run"]([str(command)])

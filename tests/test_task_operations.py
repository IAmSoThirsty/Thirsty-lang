"""Verify the common task API through both governed hosts."""

import os
import ssl
import subprocess
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from threading import Event, Thread

import pytest

from utf.thirsty_lang import https_tools, task_operations
from utf.thirsty_lang.async_dns import TASK_TAG
from utf.thirsty_lang.task_scope import TaskKind, TaskScope

from .test_async_https import PEER, build, policy_text, run_hosts
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_package_fetch import certificate as certificate
from .test_package_fetch import mirror
from .test_portable_https import TRUSTED_HOST
from .test_portable_https import dns_certificate as dns_certificate

IMPORT = 'import "thirst::tasks" as tasks\n'
DNS_IMPORT = 'import "thirst::async_dns" as dns\n'
DNS_TARGET = "thirst::dns.lookup:localhost."


def policy(*targets):
    return policy_text(*targets).replace(
        '["thirst::async_https",', '["thirst::tasks", "thirst::async_https",',
    )


def test_generic_first_class_join_keeps_adapter_result_types(tmp_path, dns_certificate, monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    path = "/mirror/work"
    with mirror(dns_certificate, {path: (200, b"response")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + path
        https_target = https_tools.prepare_get(url, PEER).policy_target
        run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink finish = tasks.join
drink fake: Any = {{}}
spillage {{ tasks.ready(fake) }} error {{ pour "not a task" }}
drink addresses: Tuple[String] = finish(dns.begin("localhost"))
pour length(addresses) > 0
drink result = finish(net.begin_get("{url}", "{PEER}"))
pour result["status"]
drink pending = dns.begin("localhost")
glass retire(value: Task[Any]) -> Bool effects [] {{ return tasks.cancel(value) }}
pour retire(pending)
spillage {{ finish(pending) }} error {{ pour "retired" }}
''', policy(DNS_TARGET, https_target), output="not a task\nTrue\n200\nTrue\nretired\n")
        assert requests == [path, path]


def test_generic_join_can_satisfy_declared_callable_and_callback_contracts(
    tmp_path, dns_certificate, monkeypatch,
):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    target = "/mirror/callback"
    with mirror(dns_certificate, {target: (200, b"response")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + target
        run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink broad: Callable[Task[Any], Any] = tasks.join
drink resolve: Callable[Task[Tuple[String]], Tuple[String]] = tasks.join
drink resolve_also: Callable[Task[Tuple[Any]], Tuple[String]] = tasks.join
drink dns_task = dns.begin("localhost")
pour length(resolve(dns_task)) > 0
pour length(resolve_also(dns.begin("localhost"))) > 0
drink next_dns: Task[Any] = dns.begin("localhost")
drink checked: Tuple[String] = broad(next_dns)
pour length(checked) > 0
glass status(
    finish: Callable[Task[Dict[String, Any]], Dict[String, Any]],
    handle: Task[Dict[String, Any]]
) -> Int {{ return finish(handle)["status"] }}
drink request = net.begin_get("{url}", "{PEER}")
pour status(tasks.join, request)
''', policy(DNS_TARGET, https_tools.prepare_get(url, PEER).policy_target),
            output="True\nTrue\nTrue\n200\n")
        assert requests == [target, target]


@pytest.mark.parametrize("declaration", [
    "Callable[Any, Any]",
    "Callable[Task[Any], Int]",
    "Callable[Task[Tuple[String]], Int]",
])
def test_join_rejects_callable_contracts_that_promise_too_much(tmp_path, declaration):
    source = write(
        tmp_path / "contract.thirsty",
        IMPORT + f"drink finish: {declaration} = tasks.join\n",
    )
    rules = write(tmp_path / "type.tarl", policy())
    launch(tmp_path, "build", source, "--policy", rules, code=1, error="E021")


@pytest.mark.parametrize(
    "call,pending,adapter",
    [
        ("tasks.join", 'dns.begin("localhost")', DNS_IMPORT),
        ("finish", 'dns.begin("localhost")', DNS_IMPORT),
        (
            "finish",
            'net.begin_get("https://127.0.0.1/test", "127.0.0.1")',
            'import "thirst::async_https" as net\n',
        ),
    ],
)
def test_checker_rejects_wrong_declared_result_from_generic_join(tmp_path, call, pending, adapter):
    source = write(tmp_path / "type.thirsty", IMPORT + adapter + f'''
drink finish = tasks.join
drink wrong: Int = {call}({pending})
''')
    rules = write(tmp_path / "type.tarl", policy(DNS_TARGET))
    launch(tmp_path, "build", source, "--policy", rules, code=1, error="E021")


@pytest.mark.parametrize("operation", ["ready", "join"])
def test_generic_operation_cannot_observe_task_under_restricted_consumer(tmp_path, operation):
    run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink pending = dns.begin("localhost")
glass restricted(value: Task[Any]) effects [] {{ tasks.{operation}(value) }}
spillage {{ restricted(pending) }} error {{ pour "unexpected recovery" }}
''', policy(DNS_TARGET), code=2, output="", error="governance denied")


@contextmanager
def gated_peer(certificate_files):
    started = Event()
    allow_response = Event()
    sent = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            started.set()
            if not allow_response.wait(20):
                return
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            self.wfile.flush()
            sent.set()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer((PEER, 0), Handler) as server:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(*certificate_files)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"https://{TRUSTED_HOST}:{server.server_port}/task", started, allow_response, sent
        finally:
            allow_response.set()
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("command", ["run", "run-js"])
def test_readiness_changes_without_consuming_a_live_tls_result(
    tmp_path, dns_certificate, monkeypatch, command,
):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    with gated_peer(dns_certificate) as (url, started, allow_response, sent):
        rules, hosts = build(tmp_path, IMPORT + f'''
drink pending = net.begin_get("{url}", "{PEER}", 15000)
drink mut signal: String = ""
sip signal
pour tasks.ready(pending)
sip signal
drink mut completed: Bool = false
times 400 {{
    completed = tasks.ready(pending)
    thirsty (completed) {{ break }}
}}
pour completed
drink result = tasks.join(pending)
pour result["status"]
spillage {{ tasks.ready(pending) }} error {{ pour "consumed" }}
''', policy(https_tools.prepare_get(url, PEER).policy_target))
        argv = [
            sys.executable, "-I", "-B", "-u", "-m", "utf.thirsty_lang.cli", command,
            str(dict(hosts)[command]), "--policy", str(rules), "--authority", "task-test",
            "--timeout-seconds", "45",
        ]
        lines = Queue()
        with subprocess.Popen(
            argv, cwd=tmp_path, env={**os.environ, "PYTHONUTF8": "1"},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as process:
            assert process.stdin is not None and process.stdout is not None
            try:
                assert started.wait(12), "TLS peer did not observe the request"
                first_line = Thread(
                    target=lambda: lines.put(process.stdout.readline()), daemon=True,
                )
                first_line.start()
                process.stdin.write(b"probe\n")
                process.stdin.flush()
                assert lines.get(timeout=10).splitlines() == [b"False"]
                first_line.join(timeout=1)
                allow_response.set()
                assert sent.wait(4), "TLS fixture did not send its response"
                output, diagnostics = process.communicate(b"finish\n", timeout=30)
                assert process.returncode == 0, diagnostics
                assert output.splitlines() == [b"True", b"200", b"consumed"]
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()


def test_scope_readiness_checks_subject_kind_and_retirement():
    kind = TaskKind[int]()
    other_kind = TaskKind[int]()
    released = Event()
    scope = TaskScope(lambda: None)

    def work(checkpoint):
        assert released.wait(10)
        checkpoint()
        return 7

    ticket = scope.start(kind, "result", work, subject="owner")
    try:
        assert not scope.ready(kind, ticket, subject="owner")
        with pytest.raises(ValueError, match="not active"):
            scope.ready(other_kind, ticket, subject="owner")
        with pytest.raises(ValueError, match="not active"):
            scope.ready(kind, ticket, subject="other")
        released.set()
        assert scope.join(kind, ticket, lambda: None, subject="owner") == 7
        with pytest.raises(ValueError, match="not active"):
            scope.ready(kind, ticket, subject="owner")
    finally:
        released.set()
        scope.close()


def test_one_shot_wire_cannot_report_task_readiness():
    payload = dict(
        envelope(policy(DNS_TARGET), task_operations.READY_OP),
        value="1" * 32,
        kind=TASK_TAG,
    )
    code, output, _ = exchange(payload, private_json=True)
    assert (code, output) == (1, b"")

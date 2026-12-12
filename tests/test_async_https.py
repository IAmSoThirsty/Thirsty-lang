"""Verify portable HTTPS tasks against real certificate-verified loopback peers."""

import os
import shutil
import ssl
import subprocess
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

from utf.thirsty_lang import async_https, https_tools
from utf.thirsty_lang.task_scope import TaskKind, TaskScope

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_package_fetch import certificate as certificate
from .test_package_fetch import mirror
from .test_portable_https import TRUSTED_HOST
from .test_portable_https import dns_certificate as dns_certificate
from .test_portable_https_post import receiver

HEADERS = 'import "thirst::async_https" as net\n'
PEER = "127.0.0.1"


def policy_text(*targets):
    return (
        'when action == "import" and target in ["thirst::async_https", "thirst::async_dns", "thirst::collections"] => ALLOW\n'
        + "".join(f'when action == "network" and target == "{target}" => ALLOW\n' for target in targets)
        + 'when action == "write" and target == "stdout" => ALLOW\n'
        + 'when action == "read" and target == "stdin" => ALLOW\n'
        + 'when true => DENY\n'
    )


def build(root, program, policy):
    if shutil.which("node") is None:
        pytest.skip("Node is required for asynchronous HTTPS host parity")
    source = write(root/"request.thirsty", HEADERS + program)
    rules = write(root/"request.tarl",policy)
    launch(root,"build",source,"--policy",rules)
    return rules, (("run",source),("run-js",source.with_suffix(".js")))


def run_hosts(root, program, policy, **checks):
    rules, hosts = build(root,program,policy)
    for command, artifact in hosts:
        launch(root,command,artifact,"--policy",rules,"--authority","async-test",
               "--timeout-seconds",45,**checks)


def test_real_https_tasks_bind_get_identity_and_post_bytes(tmp_path, dns_certificate, monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    path = "/mirror/response"
    post_path = "/send?q=%31"
    payload = b"trusted upload"
    with (
        mirror(dns_certificate,{path:(200,b"verified")}) as (origin, requests),
        receiver(dns_certificate) as (post_origin, received),
    ):
        get_url = origin.replace("127.0.0.1",TRUSTED_HOST).removesuffix("/mirror")+path
        post_url = post_origin + post_path
        get = https_tools.prepare_get(get_url,PEER)
        post = https_tools.prepare_post(post_url,PEER,payload,"application/json")
        program = f'''import "thirst::collections" as data
drink get_task: Task[Dict[String, Any]] = net.begin_get("{get_url}", "{PEER}")
drink any_task: Task[Any] = get_task
drink body: Bytes = data.encode_utf8("trusted upload")
drink post_task = net.begin_post("{post_url}", "{PEER}", body, "Application/JSON", 10000)
pour "requests started"
drink first = net.join(any_task)
pour first["status"]
pour data.decode_utf8(first["body"])
drink second = net.join(post_task)
pour second["status"]
pour data.decode_utf8(second["body"])
spillage {{ net.join(post_task) }} error {{ pour "consumed" }}
'''
        run_hosts(tmp_path,program,policy_text(get.policy_target,post.policy_target),
                  output="requests started\n200\nverified\n201\nconfirmed\nconsumed\n")
        assert requests == [path,path]
        assert received == [(post_path,"application/json",payload)] * 2


def test_changed_post_and_unapproved_creator_never_dispatch(tmp_path,dns_certificate,monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE",str(ca))
    with receiver(dns_certificate) as (origin, received):
        url = origin + "/send"
        allowed = https_tools.prepare_post(url,PEER,b"allowed","application/json")
        header = 'import "thirst::collections" as data\n'
        run_hosts(tmp_path/"changed",header+f'''
drink body: Bytes = data.encode_utf8("changed")
spillage {{ net.begin_post("{url}", "{PEER}", body, "application/json") }}
error {{ pour "unexpected recovery" }}
''',policy_text(allowed.policy_target),code=2,output="",error="governance denied")
        run_hosts(tmp_path/"creator",header+f'''
glass restricted() effects [] {{
    net.begin_post("{url}", "{PEER}", data.encode_utf8("allowed"), "application/json")
}}
spillage {{ restricted() }} error {{ pour "unexpected recovery" }}
''',policy_text(allowed.policy_target),code=2,output="",error="effect outside declared bound")
        assert not received


@contextmanager
def pending_peer(certificate):
    started = Event()
    disconnected = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.connection.settimeout(20)
            started.set()
            try:
                if self.rfile.read(1) == b"":
                    disconnected.set()
            except (ConnectionResetError, ssl.SSLEOFError):
                disconnected.set()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer((PEER,0),Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*certificate)
        server.socket = context.wrap_socket(server.socket,server_side=True)
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield f"https://{TRUSTED_HOST}:{server.server_port}/hold", started, disconnected
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("command", ["run","run-js"])
@pytest.mark.parametrize("finish", ["cancel","restricted-join"])
def test_request_is_in_flight_before_join_and_retired_on_exit(
    tmp_path, dns_certificate, monkeypatch, command, finish
):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE",str(ca))
    ending = 'pour net.cancel(pending)\n' if finish == "cancel" else '''
glass restricted(value: Task[Dict[String, Any]]) effects [] { net.join(value) }
spillage { restricted(pending) } error { pour "unexpected recovery" }
'''
    with pending_peer(dns_certificate) as (url, started, disconnected):
        program = f'''drink pending = net.begin_get("{url}", "{PEER}", 15000)
drink mut ready: String = ""
sip ready
''' + ending
        rules, hosts = build(tmp_path,program,policy_text(https_tools.prepare_get(url,PEER).policy_target))
        artifact = dict(hosts)[command]
        argv = [
            sys.executable,"-I","-B","-m","utf.thirsty_lang.cli",command,str(artifact),
            "--policy",str(rules),"--authority","async-test","--timeout-seconds","45",
        ]
        with subprocess.Popen(
            argv,cwd=tmp_path,env={**os.environ,"PYTHONUTF8":"1"},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        ) as process:
            try:
                assert started.wait(12), "TLS request did not reach the peer before guest input"
                output, diagnostics = process.communicate(b"go\n",timeout=30)
                if finish == "cancel":
                    assert (process.returncode, output.splitlines()) == (0, [b"True"]), diagnostics
                else:
                    assert (process.returncode,output) == (2,b""), diagnostics
                    assert b"governance denied" in diagnostics.lower()
                assert disconnected.wait(4), "worker left its peer connection open"
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()


def test_task_kind_checks_and_capacity_are_shared(tmp_path,dns_certificate,monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE",str(ca))
    with pending_peer(dns_certificate) as (url, _, _):
        destination = https_tools.prepare_get(url,PEER).policy_target
        program = f'''import "thirst::async_dns" as dns
drink first = dns.begin("localhost")
drink second = dns.begin("localhost")
drink third = dns.begin("localhost")
drink secured = net.begin_get("{url}", "{PEER}", 10000)
spillage {{ dns.begin("localhost") }} error {{ pour "full" }}
drink any_task: Task[Any] = secured
drink unknown: Any = {{}}
spillage {{ drink forged: Task[Any] = unknown }} error {{ pour "forgery rejected" }}
spillage {{ drink wrong: Task[Tuple[String]] = any_task }} error {{ pour "type rejected" }}
spillage {{ dns.cancel(any_task) }} error {{ pour "kind rejected" }}
glass discard(task: Task[Dict[String, Any]]) -> Bool effects [] {{ return net.cancel(task) }}
pour discard(secured)
drink replacement = dns.begin("localhost")
pour dns.cancel(replacement)
'''
        run_hosts(tmp_path,program,policy_text(destination,"thirst::dns.lookup:localhost."),
                  output="full\nforgery rejected\ntype rejected\nkind rejected\nTrue\nTrue\n")


def test_late_denial_retires_task_and_no_wrong_kind_can_redeem():
    scope = TaskScope(lambda: None)
    kind = TaskKind[bytes]()
    foreign_kind = TaskKind[bytes]()
    ticket = scope.start(kind,"sealed",lambda _: b"private result",subject="owner")

    def deny():
        raise PermissionError("disclosure denied")

    try:
        with pytest.raises(ValueError,match="not active"):
            scope.join(foreign_kind,ticket,lambda: None,subject="owner")
        with pytest.raises(PermissionError,match="disclosure denied"):
            scope.join(kind,ticket,lambda: None,subject="owner",authorize_delivery=deny)
        with pytest.raises(ValueError,match="not active"):
            scope.target(kind,ticket,subject="owner")
    finally:
        scope.close()


def test_one_shot_broker_cannot_start_https_task():
    url = f"https://{TRUSTED_HOST}/"
    rule = https_tools.prepare_get(url,PEER).policy_target
    req = dict(envelope(policy_text(rule),async_https.BEGIN_GET_OP),value=url,
               peer=PEER,timeout=4000,limit=4096)
    code, output, _ = exchange(req,private_json=True)
    assert (code,output) == (1,b"")

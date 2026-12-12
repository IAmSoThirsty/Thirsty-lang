"""Verify shared network allowances with real loopback adapters."""

import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from utf.thirsty_lang import dns_tools, https_stream, https_tools
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_network,
)
from utf.thirsty_lang.network_budget import (
    NETWORK_INPUT_ENV,
    NETWORK_INPUT_LIMIT_ERROR,
    NETWORK_OPERATIONS_ENV,
    NETWORK_OPERATIONS_LIMIT_ERROR,
)

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_package_fetch import certificate as certificate
from .test_package_fetch import mirror
from .test_portable_https import TRUSTED_HOST
from .test_portable_https import dns_certificate as dns_certificate

PEER = "127.0.0.1"
DNS_TARGET = "thirst::dns.lookup:localhost."
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def policy(imports, *targets):
    namespaces = ", ".join(f'"thirst::{name}"' for name in imports)
    return (
        f'when action == "import" and target in [{namespaces}] => ALLOW\n'
        + "".join(f'when action == "network" and target == "{target}" => ALLOW\n' for target in targets)
        + STDOUT + DENY
    )


def run_hosts(root, program, policies, *switches, **expected):
    if not shutil.which("node"):
        pytest.skip("Node is required for network budget parity")
    source = write(root / "network.thirsty", program)
    rules = write(root / "network.tarl", policies)
    launch(root, "build", source, "--policy", rules)
    for command, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            root, command, artifact, "--policy", rules, "--authority", "budget-test",
            "--timeout-seconds", "45", *switches, **expected,
        )


def test_dispatch_limit_spans_dns_tasks_and_https_streams(tmp_path, dns_certificate, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    # A verified launch takes the operator's options even with inherited copies.
    monkeypatch.setenv(NETWORK_OPERATIONS_ENV.lower(), "0")
    monkeypatch.setenv(NETWORK_INPUT_ENV, "0")
    path = "/mirror/work"
    with mirror(dns_certificate, {path: (200, b"ok")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + path
        target = https_tools.prepare_get(url, PEER).policy_target
        stream_target = https_stream.prepare(url, PEER, 12_000, 32, 2).target
        script = f'''import "thirst::dns" as dns
import "thirst::async_https" as asyncnet
import "thirst::tasks" as tasks
import "thirst::https_stream" as stream

drink addresses = dns.lookup("localhost")
drink pending = asyncnet.begin_get("{url}", "{PEER}", 12000)
pour tasks.wait_all(12000, pending)
pour tasks.ready(pending)
drink reply = tasks.join(pending)
pour reply["status"]
drink unopened = stream.get("{url}", "{PEER}", 12000, 32, 2)
spillage {{
    for chunk in unopened {{ pour chunk }}
}} error {{ pour "recovered" }}
pour "continued"
'''
        run_hosts(
            tmp_path, script, policy(("dns", "async_https", "tasks", "https_stream"),
                                     DNS_TARGET, target, stream_target),
            "--max-network-operations", 2, code=1,
            output="True\nTrue\n200\n", error=NETWORK_OPERATIONS_LIMIT_ERROR,
        )
        assert requests == [path, path], requests


def test_input_limit_spans_buffered_async_and_stream_payloads(tmp_path, dns_certificate, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    first, second, third = "/mirror/first", "/mirror/second", "/mirror/third"
    responses = {first: (200, b"abc"), second: (200, b"d"), third: (200, b"efgh")}
    with mirror(dns_certificate, responses) as (origin, requests):
        base = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror")
        left, center, right = base + first, base + second, base + third
        direct_targets = [https_tools.prepare_get(url, PEER).policy_target for url in (left, center)]
        stream_target = https_stream.prepare(right, PEER, 12_000, 32, 2).target
        script = f'''import "thirst::https" as buffered
import "thirst::async_https" as asyncnet
import "thirst::https_stream" as stream

drink initial = buffered.get("{left}", "{PEER}", 12000)
pour initial["status"]
drink done = asyncnet.join(asyncnet.begin_get("{center}", "{PEER}", 12000))
pour done["status"]
spillage {{
    for chunk in stream.get("{right}", "{PEER}", 12000, 32, 2) {{ pour chunk[0] }}
}} error {{ pour "recovered" }}
pour "continued"
'''
        run_hosts(
            tmp_path, script, policy(("https", "async_https", "https_stream"),
                                     *direct_targets, stream_target),
            "--max-network-input-bytes", 6, code=1,
            output="200\n200\n101\n", error=NETWORK_INPUT_LIMIT_ERROR,
        )
        assert requests == [first, second, third] * 2, requests


def test_zero_byte_allowance_accepts_an_empty_body_but_counts_dns_results(
    tmp_path, dns_certificate, monkeypatch,
):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    path = "/mirror/empty"
    with mirror(dns_certificate, {path: (200, b"")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + path
        target = https_tools.prepare_get(url, PEER).policy_target
        script = f'''import "thirst::https" as https
import "thirst::async_dns" as dns
import "thirst::tasks" as tasks

drink result = https.get("{url}", "{PEER}", 12000)
pour result["status"]
drink pending = dns.begin("localhost")
pour tasks.wait_all(10000, pending)
spillage {{ tasks.join(pending) }} error {{ pour "recovered" }}
'''
        run_hosts(
            tmp_path, script, policy(("https", "async_dns", "tasks"), target, DNS_TARGET),
            "--max-network-input-bytes", 0, code=1, output="200\nTrue\n",
            error=NETWORK_INPUT_LIMIT_ERROR,
        )
        assert requests == [path, path]


def test_policy_denial_precedes_a_zero_operation_budget(tmp_path):
    script = 'import "thirst::dns" as dns\ndns.lookup("localhost")\n'
    run_hosts(
        tmp_path, script, policy(("dns",)), "--max-network-operations", 0,
        code=2, output="", error=DNS_TARGET,
    )


def test_cancel_does_not_refund_operation_allowance(tmp_path):
    script = '''import "thirst::async_dns" as dns
import "thirst::tasks" as tasks
drink pending = dns.begin("localhost")
pour tasks.cancel(pending)
spillage { dns.begin("localhost") } error { pour "recovered" }
'''
    run_hosts(
        tmp_path, script, policy(("async_dns", "tasks"), DNS_TARGET),
        "--max-network-operations", 1, code=1, output="True\n",
        error=NETWORK_OPERATIONS_LIMIT_ERROR,
    )


@pytest.mark.parametrize("key", ["max_network_operations", "max_network_input_bytes"])
@pytest.mark.parametrize("value", [-1, True, 1.0, "4", 2**63])
def test_execution_limits_reject_out_of_profile_network_values(key, value):
    with pytest.raises(ValueError, match=key):
        ExecutionLimits(**{key: value})


@pytest.mark.parametrize(
    ("options", "charge", "expected"),
    [
        ({"max_network_operations": 0}, {"operations": 1}, NETWORK_OPERATIONS_LIMIT_ERROR),
        ({"max_network_input_bytes": 0}, {"input_bytes": 1}, NETWORK_INPUT_LIMIT_ERROR),
    ],
)
def test_reference_definer_limit_accounts_for_prior_work_and_run_resets(
    options, charge, expected,
):
    caller = ExecutionDomain()
    restricted = ExecutionDomain(ExecutionLimits(**options))
    try:
        with pytest.raises(ExecutionStopped, match=expected):
            with caller.enter():
                charge_network(**charge)
                with restricted.enter():
                    pytest.fail("the stricter owner already has exhausted its network allowance")
        with caller.enter():
            charge_network(**charge)
    finally:
        caller.close()
        restricted.close()


def test_reference_legacy_http_charges_operation_before_contact_and_bytes_before_delivery(tmp_path):
    contacts = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            contacts.append(self.path)
            body = "café".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer((PEER, 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://{PEER}:{server.server_port}/legacy"
            script = write(tmp_path / "legacy.thirsty",
                           f'import "thirst::http" as http\npour http.get("{url}")\n')
            rules = write(tmp_path / "legacy.tarl", policy(("http",), f"thirst::http.get:{url}"))
            common = ("run", script, "--policy", rules, "--authority", "legacy-test")
            launch(tmp_path, *common, "--max-network-operations", 0, code=1, output="",
                   error=NETWORK_OPERATIONS_LIMIT_ERROR)
            assert contacts == []
            launch(tmp_path, *common, "--max-network-input-bytes", 4, code=1, output="",
                   error=NETWORK_INPUT_LIMIT_ERROR)
            launch(tmp_path, *common, "--max-network-input-bytes", 5, output="café\n")
            assert contacts == ["/legacy", "/legacy"]
        finally:
            server.shutdown()
            thread.join()


def test_reference_legacy_adapter_charges_datagram_but_allows_cleanup(tmp_path):
    source = write(
        tmp_path / "udp.thirsty",
        '''import "thirst::net" as net
drink receiver = net.udp_bind(0, "127.0.0.1")
drink result = net.udp_send("127.0.0.1", receiver["port"], "abc")
drink packet = net.udp_receive(receiver["handle"])
pour packet["received"]
pour net.close(receiver["handle"])
''',
    )
    rules = write(
        tmp_path / "udp.tarl",
        'when action == "import" and target == "thirst::net" => ALLOW\n'
        'when action == "network" => ALLOW\n' + STDOUT + DENY,
    )
    common = ("run", source, "--policy", rules, "--authority", "loopback-test",
              "--max-network-operations", 3)
    launch(tmp_path, *common, "--max-network-input-bytes", 2, code=1, output="",
           error=NETWORK_INPUT_LIMIT_ERROR)
    launch(tmp_path, *common, "--max-network-input-bytes", 3, output="3\nTrue\n")


def test_verified_node_one_shot_reply_cannot_avoid_run_budget(monkeypatch):
    monkeypatch.setenv(NETWORK_OPERATIONS_ENV, "0")
    monkeypatch.setenv(NETWORK_INPUT_ENV, "0")
    message = dict(envelope(policy(("dns",), DNS_TARGET), dns_tools.LOOKUP_OP),
                   value="localhost", timeout=1000)
    code, output, diagnostic = exchange(message, private_json=True)
    assert (code, output) == (1, b"")
    assert "budget requires a verified private broker session" in diagnostic

"""Reference and Node address lookup conformance using the OS loopback name."""

import json
import shutil
from io import BytesIO, StringIO
from ipaddress import ip_address

import pytest

from utf.thirsty_lang import dns_tools, js_policy, network_worker

from .test_js_source_modules import launch, write

IMPORT_ONLY = (
    'when action == "import" and target == "thirst::dns" => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)
ALLOW = (
    'when action == "network" and target == "thirst::dns.lookup:localhost." => ALLOW\n'
    + IMPORT_ONLY
)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "127.0.0.1",
        "::1",
        "999.1",
        "0xabc",
        "http://localhost",
        "a..localhost",
        "lôcalhost",
        "localhost\n",
        "user@localhost",
        "localhost:80",
    ],
)
def test_reject_non_dns_spellings(name):
    with pytest.raises(ValueError):
        dns_tools.canonical_name(name)


def test_normalization_and_sorting_never_open_a_connection():
    assert dns_tools.canonical_name("LoCaLhOsT") == "localhost."
    assert dns_tools.canonical_name("LOCALHOST.") == "localhost."
    assert dns_tools._addresses(
        ["::1", "127.0.0.2", "::ffff:7f00:0001", "127.0.0.1"]
    ) == ["127.0.0.1", "127.0.0.2", "::1"]
    with pytest.raises(ValueError, match="too many"):
        dns_tools._addresses(f"192.0.2.{number}" for number in range(65))
    with pytest.raises(ValueError, match="Invalid address"):
        dns_tools._addresses(["fe80::1%12"])


def test_stopped_lookup_reaps_the_real_resolver(monkeypatch):
    workers = []
    original = network_worker.subprocess.Popen

    def observe(*args, **kwargs):
        worker = original(*args, **kwargs)
        workers.append(worker)
        return worker

    class Stopped(Exception):
        pass

    def checkpoint():
        if workers:
            raise Stopped

    monkeypatch.setattr(network_worker.subprocess, "Popen", observe)
    with pytest.raises(Stopped):
        dns_tools.lookup("localhost", 10000, checkpoint=checkpoint)
    assert len(workers) == 1
    assert workers[0].poll() is not None


def test_private_broker_denies_before_worker_creation(monkeypatch):
    workers = []
    original = network_worker.subprocess.Popen

    def observe(*args, **kwargs):
        worker = original(*args, **kwargs)
        workers.append(worker)
        return worker

    monkeypatch.setattr(network_worker.subprocess, "Popen", observe)
    base = {
        "op": dns_tools.LOOKUP_OP,
        "value": "LOCALHOST",
        "timeout": 10000,
        "authority": "net-test",
    }
    for fields in ({"policy": IMPORT_ONLY}, {"policy": ALLOW, "effects": []}):
        request = {**base, **fields}
        output, error = BytesIO(), StringIO()
        result = js_policy._serve(
            BytesIO(json.dumps(request).encode("ascii")),
            output,
            error,
            private_json=True,
        )
        assert result == 2
        assert output.getvalue() == b""
        assert "localhost." in error.getvalue()
    assert workers == []


def test_portable_dns_lookup_and_terminal_denial(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for resolver host parity")
    source = write(
        tmp_path / "loopback.thirsty",
        """module lookup: governed
import "thirst::dns" as dns
glass addresses() -> Reservoir[String] effects [network "thirst::dns.lookup:localhost."] {
    return dns.lookup("LOCALHOST", 10000)
}
drink answer: Reservoir[String] = addresses()
for host in answer { pour host }
""",
    )
    denied = write(tmp_path / "deny.tarl", IMPORT_ONLY)
    allow = write(tmp_path / "allow.tarl", ALLOW)
    outputs = []
    for policy, expected in ((allow, 0), (denied, 2)):
        launch(tmp_path, "build", source, "--policy", policy)
        for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
            result = launch(
                tmp_path,
                host,
                artifact,
                "--policy",
                policy,
                "--authority",
                "net-test",
                "--timeout-seconds",
                45,
                code=expected,
                output="" if expected else None,
                error="thirst::dns.lookup:localhost." if expected else None,
            )
            if not expected:
                addresses = result.stdout.splitlines()
                assert addresses and len(addresses) == len(set(addresses))
                assert all(ip_address(address).is_loopback for address in addresses)
                outputs.append(addresses)
    assert outputs[0] == outputs[1]


def test_invalid_timeout_is_recoverable_without_network_authority(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for resolver host parity")
    source = write(
        tmp_path / "invalid-timeout.thirsty",
        """import "thirst::dns" as dns
spillage { dns.lookup("localhost", 0) }
error { pour "invalid timeout" }
""",
    )
    policy = write(tmp_path / "no-network.tarl", IMPORT_ONLY)
    launch(tmp_path, "build", source, "--policy", policy)
    for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            artifact,
            "--policy",
            policy,
            "--authority",
            "net-test",
            output="invalid timeout\n",
        )

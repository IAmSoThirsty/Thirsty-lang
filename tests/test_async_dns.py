"""Actual resolver tasks on both hosts, plus worker-lifetime checks."""

import shutil
from ipaddress import ip_address
from time import monotonic, sleep

import pytest

from utf.thirsty_lang.async_dns import BEGIN_OP
from utf.thirsty_lang.network_worker import run_worker
from utf.thirsty_lang.task_scope import MAX_PENDING_TASKS, TaskKind, TaskScope

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

IMPORT = 'import "thirst::async_dns" as dns\n'
ALLOW = (
    'when action == "import" and target == "thirst::async_dns" => ALLOW\n'
    'when action == "network" and target == "thirst::dns.lookup:localhost." => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


def run_hosts(root, program, *, code=0, output=None, error=None):
    if shutil.which("node") is None:
        pytest.skip("Node is required for asynchronous DNS host parity")
    source = write(root / "lookup.thirsty", IMPORT + program)
    policy = write(root / "lookup.tarl", ALLOW)
    launch(root, "build", source, "--policy", policy)
    responses = []
    for command, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        result = launch(
            root,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "async-test",
            "--timeout-seconds",
            45,
            code=code,
            output=output,
            error=error,
        )
        responses.append(result.stdout)
    return responses


def test_resolver_runs_behind_same_typed_task_and_single_use_join(tmp_path):
    program = """drink pending: Task[Tuple[String]] = dns.begin("LOCALHOST", 10000)
drink alias: Task[Any] = pending
pour "before join"
drink addresses: Tuple[String] = dns.join(pending)
for address in addresses { pour address }
spillage { dns.join(alias) }
error { pour "consumed" }
"""
    reference, node = run_hosts(tmp_path, program)
    assert reference == node
    head, *addresses, tail = reference.splitlines()
    assert (head, tail) == ("before join", "consumed")
    assert addresses and all(ip_address(address).is_loopback for address in addresses)


@pytest.mark.parametrize("gate", ["begin", "join"])
def test_denial_remains_terminal_at_dispatch_and_delivery(tmp_path, gate):
    if gate == "begin":
        program = """glass blocked() effects [] { dns.begin("localhost") }
spillage { blocked() } error { pour "unexpected recovery" }
"""
    else:
        program = """drink pending = dns.begin("localhost", 10000)
glass restricted(value: Task[Tuple[String]]) effects [] { dns.join(value) }
spillage { restricted(pending) } error { pour "unexpected recovery" }
"""
    run_hosts(tmp_path, program, code=2, output="", error="governance denied")


def test_cancel_from_restricted_holder_and_reuse_pending_capacity(tmp_path):
    program = """glass discard(value: Task[Any]) -> Bool effects [] {
    return dns.cancel(value)
}
drink first = dns.begin("localhost")
drink second = dns.begin("localhost")
drink third = dns.begin("localhost")
drink fourth = dns.begin("localhost")
spillage { dns.begin("localhost") } error { pour "full" }
pour discard(first)
spillage { dns.join(first) } error { pour "cancelled" }
drink replacement = dns.begin("localhost")
pour dns.cancel(replacement)
"""
    assert MAX_PENDING_TASKS == 4
    run_hosts(tmp_path, program, output="full\nTrue\ncancelled\nTrue\n")


def test_any_cannot_turn_an_integer_into_a_typed_task(tmp_path):
    program = """drink pending = dns.begin("localhost")
drink unknown: Any = 42
spillage { drink unrelated: Task[Tuple[String]] = unknown }
error { pour "wrong task type" }
pour dns.cancel(pending)
"""
    run_hosts(tmp_path, program, output="wrong task type\nTrue\n")


@pytest.mark.parametrize("retirement", ["cancel", "scope-exit"])
def test_actual_worker_starts_before_join_and_is_reaped(tmp_path, retirement):
    ready = tmp_path / "ready"
    permit = tmp_path / "permit"
    late = tmp_path / "late"
    worker = write(
        tmp_path / "worker.py",
        "from pathlib import Path\nfrom time import sleep\n"
        f"Path({str(ready)!r}).touch()\n"
        f"while not Path({str(permit)!r}).exists(): sleep(0.01)\n"
        f"Path({str(late)!r}).touch()\n",
    )
    kind = TaskKind[bytes]()
    owner = TaskScope(lambda: None)
    foreign = TaskScope(lambda: None)

    def work(checkpoint):
        return run_worker(
            str(worker),
            b"",
            label="task fixture",
            timeout_ms=12000,
            output_limit=1,
            checkpoint=checkpoint,
        )

    try:
        ticket = owner.start(kind, "fixture", work, subject="fixture-owner")
        end = monotonic() + 8
        while not ready.exists() and monotonic() < end:
            sleep(0.01)
        assert ready.exists(), "worker had not started before join or cancel"
        assert owner.target(kind, ticket, subject="fixture-owner") == "fixture"
        with pytest.raises(ValueError, match="not active"):
            foreign.target(kind, ticket, subject="fixture-owner")
        with pytest.raises(ValueError, match="not active"):
            owner.target(kind, ticket, subject="unrelated-subject")
        if retirement == "cancel":
            assert owner.cancel(kind, ticket, subject="fixture-owner")
        else:
            owner.close()
        permit.touch()
        sleep(0.12)
        assert not late.exists()
        with pytest.raises(ValueError, match="not active"):
            owner.join(kind, ticket, lambda: None, subject="fixture-owner")
    finally:
        owner.close()
        foreign.close()


def test_node_async_dispatch_requires_the_launch_owned_session():
    request = dict(envelope(ALLOW, BEGIN_OP), value="localhost", timeout=5000)
    code, output, _ = exchange(request, private_json=True)
    assert (code, output) == (1, b"")

"""Task selection exercises the real governed hosts and native scheduler."""

import json
import os
import subprocess
import sys
from concurrent.futures import Future
from concurrent.futures import wait as native_wait
from io import BytesIO, StringIO
from threading import Event
from time import monotonic, sleep

import pytest

from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang import (
    async_dns,
    async_https,
    https_tools,
    task_operations,
    task_scope,
)
from utf.thirsty_lang.interpreter import GovernanceViolation, Interpreter
from utf.thirsty_lang.js_policy import _serve
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED
from utf.thirsty_lang.task_scope import MAX_WAIT_MS, TaskKind, TaskScope

from .test_async_https import PEER, build, pending_peer, run_hosts
from .test_js_policy import envelope, exchange
from .test_package_fetch import certificate as certificate
from .test_package_fetch import mirror
from .test_portable_https import TRUSTED_HOST
from .test_portable_https import dns_certificate as dns_certificate
from .test_task_operations import DNS_IMPORT, DNS_TARGET, IMPORT, gated_peer, policy


def test_wait_then_join_with_different_adapter_types(tmp_path, dns_certificate, monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    with pending_peer(dns_certificate) as (url, started, disconnected):
        target = https_tools.prepare_get(url, PEER).policy_target
        run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink held = net.begin_get("{url}", "{PEER}", 15000)
drink lookup = dns.begin("localhost", 10000)
drink select = tasks.wait_any
pour select(10000, held, lookup)
drink addresses: Tuple[String] = tasks.join(lookup)
pour length(addresses) > 0
pour select(0, held)
pour select(30, held)
pour tasks.cancel(held)
''', policy(DNS_TARGET, target), output="1\nTrue\n-1\n-1\nTrue\n")
        assert started.is_set(), "at least one live TLS worker should reach the fixture"
        assert disconnected.wait(3), "the TLS worker should be retired after cancellation"



def test_wait_all_times_out_on_partly_complete_group(tmp_path, dns_certificate, monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    with pending_peer(dns_certificate) as (url, started, disconnected):
        target = https_tools.prepare_get(url, PEER).policy_target
        run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink lookup = dns.begin("localhost")
drink held = net.begin_get("{url}", "{PEER}", 15000)
pour tasks.wait_all(10000, lookup)
pour tasks.wait_all(0, lookup, held)
pour tasks.wait_all(100, held, lookup)
pour length(tasks.join(lookup)) > 0
pour tasks.cancel(held)
''', policy(DNS_TARGET, target), output="True\nFalse\nFalse\nTrue\nTrue\n")
        assert started.is_set()
        assert disconnected.wait(3)


def test_wait_all_keeps_mixed_results_for_independent_joins(tmp_path, dns_certificate, monkeypatch):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    path = "/mirror/complete"
    with mirror(dns_certificate, {path: (200, b"finished")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + path
        target = https_tools.prepare_get(url, PEER).policy_target
        run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink lookup = dns.begin("localhost")
drink request = net.begin_get("{url}", "{PEER}", 15000)
drink complete = tasks.wait_all
drink finished: Bool = complete(10000, lookup, request)
pour finished
pour complete(0, request, lookup)
pour tasks.join(request)["status"]
pour length(tasks.join(lookup)) > 0
spillage {{ complete(0, lookup) }} error {{ pour "retired" }}
''', policy(DNS_TARGET, target), output="True\nTrue\n200\nTrue\nretired\n")
        assert requests == [path, path]


@pytest.mark.parametrize(("operation", "result_type"), [("wait_any", "Int"), ("wait_all", "Bool")])
def test_wait_denies_entire_group_under_live_partial_bound(
    tmp_path, dns_certificate, monkeypatch, operation, result_type,
):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    with pending_peer(dns_certificate) as (url, _started, _disconnected):
        target = https_tools.prepare_get(url, PEER).policy_target
        run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink permitted = dns.begin("localhost")
drink hidden = net.begin_get("{url}", "{PEER}", 10000)
glass restricted(first: Task[Any], second: Task[Any]) -> {result_type} effects [network "{DNS_TARGET}"] {{
    return tasks.{operation}(0, first, second)
}}
spillage {{ pour restricted(permitted, hidden) }} error {{ pour "unexpected recovery" }}
''', policy(DNS_TARGET, target), code=2, output="", error="effect outside declared bound")


@pytest.mark.parametrize("command", ["run", "run-js"])
def test_host_wait_returns_after_second_live_peer_completes(
    tmp_path, dns_certificate, monkeypatch, command,
):
    ca, _ = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    with (
        pending_peer(dns_certificate) as (held_url, held, disconnected),
        gated_peer(dns_certificate) as (reply_url, requested, release, _sent),
    ):
        targets = [https_tools.prepare_get(url, PEER).policy_target for url in (held_url, reply_url)]
        program = IMPORT + f'''
drink first = net.begin_get("{held_url}", "{PEER}", 15000)
drink second = net.begin_get("{reply_url}", "{PEER}", 15000)
pour tasks.wait_any(10000, first, second)
drink response = tasks.join(second)
pour response["status"]
pour tasks.cancel(first)
'''
        rules, hosts = build(tmp_path, program, policy(*targets))
        argv = [
            sys.executable, "-I", "-B", "-m", "utf.thirsty_lang.cli", command,
            str(dict(hosts)[command]), "--policy", str(rules), "--authority",
            "task-test", "--timeout-seconds", "45",
        ]
        with subprocess.Popen(
            argv, cwd=tmp_path, env={**os.environ, "PYTHONUTF8": "1"},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as process:
            try:
                assert held.wait(12) and requested.wait(12), "both TLS requests should be live"
                assert process.poll() is None
                release.set()
                output, diagnostics = process.communicate(timeout=25)
                assert process.returncode == 0, diagnostics
                assert output.splitlines() == [b"1", b"200", b"True"]
                assert disconnected.wait(3), "the unselected task should be retired after cancellation"
            finally:
                release.set()
                if process.poll() is None:
                    process.kill()
                    process.communicate()


@pytest.mark.parametrize("operation", ["wait_any", "wait_all"])
def test_wait_rejects_duplicate_handles_and_invalid_timeouts_on_both_hosts(tmp_path, operation):
    run_hosts(tmp_path, IMPORT + DNS_IMPORT + f'''
drink pending = dns.begin("localhost")
spillage {{ tasks.{operation}(0, pending, pending) }} error {{ pour "duplicate rejected" }}
spillage {{ tasks.{operation}(-1, pending) }} error {{ pour "negative rejected" }}
spillage {{ tasks.{operation}({MAX_WAIT_MS + 1}, pending) }} error {{ pour "oversize rejected" }}
pour tasks.cancel(pending)
''', policy(DNS_TARGET), output="duplicate rejected\nnegative rejected\noversize rejected\nTrue\n")


def test_scope_wait_keeps_tasks_and_checks_authority_before_and_after():
    kind = TaskKind[int]()
    scope = TaskScope(lambda: None)
    released = Event()
    ready = Future[int]()
    audit = []

    def slow(checkpoint):
        try:
            assert released.wait(10)
            checkpoint()
            return 5
        finally:
            ready.set_result(1)

    fast = scope.start(kind, "fast", lambda checkpoint: 7, subject="owner")
    held = scope.start(kind, "held", slow, subject="owner")

    def check():
        audit.append("observe")

    def deny_after_wait():
        check()
        if len(audit) == 2:
            raise PermissionError("observation revoked")

    try:
        pair = ((kind, held), (kind, fast))
        assert scope.wait_any(pair, 1000, lambda: None, check, subject="owner") == 1
        assert audit == ["observe", "observe"]
        audit.clear()
        with pytest.raises(PermissionError, match="revoked"):
            scope.wait_any(pair, 1000, lambda: None, deny_after_wait, subject="owner")
        assert audit == ["observe", "observe"]
        assert scope.ready(kind, fast, subject="owner")
        released.set()
        assert ready.result(timeout=5) == 1
        end = monotonic() + 5
        while not scope.ready(kind, held, subject="owner") and monotonic() < end:
            sleep(0.01)
        assert scope.ready(kind, held, subject="owner")
        assert scope.wait_any(pair, 0, lambda: None, check, subject="owner") == 0
        assert scope.join(kind, held, lambda: None, subject="owner") == 5
        assert scope.join(kind, fast, lambda: None, subject="owner") == 7
    finally:
        released.set()
        scope.close()


@pytest.mark.parametrize(("method", "pending_result"), [("wait_any", -1), ("wait_all", False)])
def test_wait_times_out_and_honors_execution_stop(method, pending_result):
    kind = TaskKind[int]()
    scope = TaskScope(lambda: None)
    held = Event()
    checks = 0

    def work(_checkpoint):
        assert held.wait(10)
        return 3

    def stop():
        nonlocal checks
        checks += 1
        if checks == 3:
            raise TimeoutError("owner stop")

    ticket = scope.start(kind, "held", work)
    try:
        start = monotonic()
        wait_group = getattr(scope, method)
        result = wait_group(((kind, ticket),), 35, lambda: None, lambda: None)
        assert result == pending_result and type(result) is type(pending_result)
        assert monotonic() - start >= 0.025
        assert not scope.ready(kind, ticket)
        with pytest.raises(TimeoutError, match="owner stop"):
            wait_group(((kind, ticket),), 1000, stop, lambda: None)
        assert not scope.ready(kind, ticket)
    finally:
        held.set()
        scope.close()


@pytest.mark.parametrize(("method", "expected"), [("wait_any", 0), ("wait_all", True)])
def test_native_completion_wins_when_owner_resumes_after_timeout(monkeypatch, method, expected):
    kind = TaskKind[int]()
    scope = TaskScope(lambda: None)
    released = Event()
    scheduler_resumed = Event()

    def work(_checkpoint):
        assert released.wait(5)
        return 7

    def complete_before_rescheduling(futures, *, timeout, return_when):
        released.set()
        result = native_wait(futures, timeout=max(timeout, 2), return_when=return_when)
        assert result.done
        scheduler_resumed.set()
        return result

    monkeypatch.setattr(task_scope, "wait", complete_before_rescheduling)
    monkeypatch.setattr(task_scope, "monotonic", lambda: 2.0 if scheduler_resumed.is_set() else 0.0)
    ticket = scope.start(kind, "result", work)
    try:
        wait_group = getattr(scope, method)
        result = wait_group(((kind, ticket),), 1000, lambda: None, lambda: None)
        assert result == expected and type(result) is type(expected)
        assert scope.ready(kind, ticket)
    finally:
        released.set()
        scope.close()


def test_wait_all_counts_failed_work_and_retains_individual_results():
    scope = TaskScope(lambda: None)
    kind = TaskKind[int]()

    def fail(_checkpoint):
        raise LookupError("native failure")

    try:
        broken = scope.start(kind, "broken", fail)
        successful = scope.start(kind, "successful", lambda _checkpoint: 7)
        handles = ((kind, broken), (kind, successful))
        assert scope.wait_all(handles, 5000, lambda: None, lambda: None)
        assert scope.join(kind, successful, lambda: None) == 7
        with pytest.raises(LookupError, match="native failure"):
            scope.join(kind, broken, lambda: None)
    finally:
        scope.close()


@pytest.mark.parametrize("method", ["wait_any", "wait_all"])
@pytest.mark.parametrize("retire_on", [1, 2])
def test_wait_rechecks_active_members_after_authorization(method, retire_on):
    scope = TaskScope(lambda: None)
    kind = TaskKind[int]()
    checks = 0

    try:
        retired = scope.start(kind, "retired", lambda checkpoint: 1)
        kept = scope.start(kind, "kept", lambda checkpoint: 2)

        def check():
            nonlocal checks
            checks += 1
            if checks == retire_on:
                scope.cancel(kind, retired)

        wait_group = getattr(scope, method)
        with pytest.raises(ValueError, match="Task is not active"):
            wait_group(((kind, retired), (kind, kept)), 1000, lambda: None, check)
        assert checks == retire_on
        assert scope.join(kind, kept, lambda: None) == 2
    finally:
        scope.close()


@pytest.mark.parametrize("operation", ["wait_any", "wait_all"])
@pytest.mark.parametrize("change", ["authority", "policy", "restored-policy"])
def test_reference_group_disclosure_rechecks_earlier_task_owner(change, operation):
    allowed = PolicyParser.parse("when true => ALLOW")
    denied = PolicyParser.parse("when true => DENY")
    runtimes = [TarlRuntime(allowed) for _ in range(3)]
    first, second, caller = (
        Interpreter().attach_tarl(runtime).set_authority(authority)
        for runtime, authority in zip(runtimes, ("first", "second", "caller"), strict=True)
    )
    evaluations = 0
    original = runtimes[1].evaluate_with_proof

    def observe_with_rebinding(context, *args, **kwargs):
        nonlocal evaluations
        result = original(context, *args, **kwargs)
        if context["action"] == "network":
            evaluations += 1
            if evaluations == 2:
                if change == "authority":
                    first.set_authority(None)
                else:
                    runtimes[0].set_policy(denied)
                    if change == "restored-policy":
                        runtimes[0].set_policy(allowed)
        return result

    try:
        with caller._execution_domain.enter():
            first_task = first._wrap_imported_module_capabilities(
                async_dns.MODULE, async_dns.exports(),
            )["begin"]("localhost")
            second_task = second._wrap_imported_module_capabilities(
                async_dns.MODULE, async_dns.exports(),
            )["begin"]("localhost")
            operations = caller._wrap_imported_module_capabilities(
                task_operations.MODULE, task_operations.exports(),
            )
            runtimes[1].evaluate_with_proof = observe_with_rebinding
            with pytest.raises(GovernanceViolation, match="binding changed|policy or audit configuration changed"):
                operations[operation](0, first_task, second_task)
            assert evaluations == 2
    finally:
        for interpreter in (first, second, caller):
            interpreter.close()
        for runtime in runtimes:
            runtime.shutdown()


@pytest.mark.parametrize(("op", "response"), [
    (task_operations.WAIT_ANY_OP, b"0"),
    (task_operations.WAIT_ALL_OP, b"true"),
])
def test_broker_checks_each_candidate_bound_and_subject(op, response):
    scope = TaskScope(lambda: None)
    other_target = "thirst::dns.lookup:other.example."
    first = scope.start(async_dns.KIND, DNS_TARGET, lambda checkpoint: ("127.0.0.1",), subject="task-test")
    second = scope.start(async_dns.KIND, other_target, lambda checkpoint: ("127.0.0.1",), subject="task-test")
    rules = policy(DNS_TARGET, other_target)

    def request(entries, *, outer=None, authority="task-test"):
        payload = dict(
            envelope(rules, op),
            value=entries, timeout_ms=0, authority=authority,
        )
        if outer is not None:
            payload["effects"] = outer
        expected = StringIO()
        output = BytesIO()
        code = _serve(
            BytesIO(json.dumps(payload).encode("ascii")), output, expected,
            private_json=True, private_session=True, tasks=scope,
        )
        return code, output.getvalue(), expected.getvalue()

    entries = [
        {"kind": async_dns.TASK_TAG, "ticket": first, "effects": None},
        {"kind": async_dns.TASK_TAG, "ticket": second, "effects": None},
    ]
    try:
        deadline = monotonic() + 5
        while monotonic() < deadline and not (
            scope.ready(async_dns.KIND, first, subject="task-test")
            and scope.ready(async_dns.KIND, second, subject="task-test")
        ):
            sleep(0.01)
        assert scope.ready(async_dns.KIND, first, subject="task-test")
        assert scope.ready(async_dns.KIND, second, subject="task-test")
        assert request(entries)[:2] == (0, response)
        denied_entry = {**entries[1], "effects": [["network", DNS_TARGET]]}
        assert request([entries[0], denied_entry])[:2] == (2, b"")
        assert request(entries, outer=[["network", DNS_TARGET]])[:2] == (2, b"")
        assert request(entries, authority="different")[:2] == (GUEST_OPERATION_FAILED, b"")
        forged = {**entries[1], "kind": async_https.TASK_TAG}
        assert request([entries[0], forged])[:2] == (GUEST_OPERATION_FAILED, b"")
        assert request([entries[0], entries[0]])[:2] == (GUEST_OPERATION_FAILED, b"")
        assert request(entries)[:2] == (0, response)
    finally:
        scope.close()


@pytest.mark.parametrize("op", sorted(task_operations.WAIT_OPS))
def test_one_shot_wire_cannot_wait_for_tasks(op):
    payload = dict(
        envelope(policy(DNS_TARGET), op),
        value=[{"kind": async_dns.TASK_TAG, "ticket": "a" * 32, "effects": None}],
        timeout_ms=0,
    )
    code, output, _ = exchange(payload, private_json=True)
    assert (code, output) == (1, b"")

"""Read types follow successful writes along continuing paths."""

import os
import subprocess
import sys

import pytest

from .test_branch_narrowing import check
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write


def test_joins_only_require_writes_on_continuing_paths(tmp_path):
    program = """glass choose(flag: Bool) -> Int {
    drink mut value: Int
    thirsty (flag) { value = 4 } hydrated { value = 6 }
    return value + 1
}
glass stop(flag: Bool) -> Int {
    drink mut value: Int
    thirsty (flag) { return -1 } hydrated { value = 7 }
    return value
}
glass literal_branch() -> Int {
    drink mut value: Int
    thirsty (true) { value = 8 }
    return value
}
pour choose(true)
pour choose(false)
pour stop(true)
pour stop(false)
pour literal_branch()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="5\n7\n-1\n7\n8\n")


def test_core_none_remains_observable_and_optional_snapshot_can_be_checked(tmp_path):
    program = """module delayed: core
drink frozen: Int
drink absent: Void = frozen
thirsty (absent == none) { pour "none" }
glass read(flag: Bool) -> Int {
    drink mut value: Int
    thirsty (flag) { value = 9 }
    drink snapshot = value
    thirsty (snapshot == none) { return -1 }
    return snapshot
}
pour read(true)
pour read(false)
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="none\n9\n-1\n")


def test_recovery_paths_and_finalizers_can_establish_assignments(tmp_path):
    program = """glass recover(fail: Bool) -> Int {
    drink mut value: Int
    spillage {
        thirsty (fail) { throw "fallback" }
        value = 5
    } error { value = 7 }
    return value
}
glass finalize() -> Int {
    drink mut value: Int
    cleanup { drink ignored = 0 } finally { value = 8 }
    return value
}
pour recover(false)
pour recover(true)
pour finalize()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="5\n7\n8\n")


def test_assigned_binding_is_available_to_a_closure(tmp_path):
    program = """glass make(seed: Int) {
    drink mut value: Int
    value = seed
    drink read = glass() -> Int { return value }
    value = seed + 1
    return read
}
drink counter = make(6)
pour counter()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="7\n")


@pytest.mark.parametrize(
    "body",
    [
        "thirsty (flag) { value = 9 }",
        "thirsty (flag) { value = 9 } hydrated { drink mut value: Int; value = 7 }",
        "refill (flag) { value = 9 }",
        "for item in [] { value = 9 }",
        "times 0 { value = 9 }",
        'spillage { value = 9 } error { pour "caught" }',
        "glass assign() { value = 9 }\nassign()",
        "drink assign = glass() { value = 9 }\nassign()",
        "thirsty (false) { value = 9 }",
        "drink value: Int",
    ],
)
def test_a_read_can_be_none_if_any_path_lacks_a_write(body):
    errors = check(
        "glass read(flag: Bool) -> Int {\n"
        "    drink mut value: Int\n"
        f"    {body}\n"
        "    return value\n"
        "}\n"
    )
    expected = "E010" if body == "drink value: Int" else "E023"
    assert any(item.code == expected for item in errors), errors
    assert all(item.code != "E901" for item in errors), errors


def test_protected_body_writes_do_not_initialize_the_finalizer_entry():
    errors = check(
        "glass read() {\n"
        "    drink mut value: Int\n"
        "    cleanup { value = 9 } finally { drink read: Int = value }\n"
        "}\n"
    )
    assert [item.code for item in errors] == ["E021"], errors


def test_dynamic_writes_apply_the_delayed_scalar_and_nominal_contracts(tmp_path):
    program = """struct Ticket { value: Int }
struct Other { value: Int }
drink mut count: Int
drink mut ticket: Ticket
drink wrong: Any = "bad"
drink other: Any = Other(1)
spillage { count = wrong } error {
    thirsty (count == none) { pour "scalar still none" }
}
spillage { ticket = other } error {
    thirsty (ticket == none) { pour "nominal still none" }
}
count = 9
ticket = Ticket(4)
pour count + ticket.value
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="scalar still none\nnominal still none\n13\n",
    )


def test_initialized_bindings_reject_dynamic_values_without_mutation(tmp_path):
    program = """struct Ticket { value: Int }
struct Other { value: Int }
fountain Item {}
drink Factory = Item
drink mut checks = 0
drink wrong: Any = "bad"
drink number: Any = 1
drink flag: Any = true
drink absent: Any = none
drink unlike: Any = Other(7)
drink ticket: Any = Ticket(9)
drink raw: Any = Factory
spillage { drink a: Int = wrong } error { checks = checks + 1 }
spillage { drink b: Int = flag } error { checks = checks + 1 }
spillage { drink c: Float = flag } error { checks = checks + 1 }
spillage { drink d: Bool = number } error { checks = checks + 1 }
spillage { drink e: String = number } error { checks = checks + 1 }
spillage { drink f: Ticket = unlike } error { checks = checks + 1 }
spillage { drink g: Ticket = absent } error { checks = checks + 1 }
spillage { drink h: Int = raw } error { checks = checks + 1 }
spillage { drink i: String = raw } error { checks = checks + 1 }
spillage { drink j: Item = raw } error { checks = checks + 1 }
drink mut current: Ticket = ticket
drink mut count: Int = number
spillage { current = unlike } error { checks = checks + 1 }
spillage { count = wrong } error { checks = checks + 1 }
drink widened: Float = number
drink copy: Any = wrong
pour checks
pour current.value
pour count
pour widened + 2.5
pour copy
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="12\n9\n1\n3.5\nbad\n",
    )


def test_initialized_binding_keeps_its_contract_across_captured_writes(tmp_path):
    program = """drink mut limit: Int = 5
glass change(value: Any) {
    limit = value
}
spillage { change("wrong") } error { pour "rejected" }
pour limit
change(8)
pour limit
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="rejected\n5\n8\n",
    )


def test_dynamic_initializer_stops_before_following_effect_on_both_hosts(tmp_path):
    program = """type Limit = Int
drink input: Any = "bad"
drink limit: Limit = input
pour "unreachable"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=1,
        output="",
        error="typed value requires Int",
    )


def test_failed_shadow_binding_evaluates_the_input_once_and_preserves_outer(tmp_path):
    program = """drink mut calls = 0
drink count: Int = 7
glass read_count(value: Int) -> Any {
    calls = calls + 1
    return "wrong"
}
spillage {
    drink count: Int = read_count(count)
    pour "accepted"
} error { pour count }
pour calls
pour count
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="7\n1\n7\n",
    )


def test_deferred_typed_write_keeps_the_contract_when_a_closure_escapes(tmp_path):
    program = """glass build() {
    drink mut value: Int
    value = 3
    glass set_value(new_value) { value = new_value }
    glass read() -> Int { return value }
    return [set_value, read]
}
drink pair: Reservoir[Any] = build()
spillage { pair[0]("bad") } error { pour "refused" }
pour pair[1]()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="refused\n3\n")


def test_sip_initializes_a_string_and_preserves_policy_admission(tmp_path):
    text = (
        "drink mut value: String\nsip value\ndrink exact: String = value\npour exact\n"
    )
    assert not check(text)
    errors = check(text.replace("value: String", "value: Int"))
    assert any(item.code == "E021" for item in errors)
    source = write(tmp_path / "input.thirsty", text)
    policy = write(tmp_path / "stdin.tarl", "when true => ALLOW\n")
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.thirsty_lang.cli",
            "run",
            str(source),
            "--policy",
            str(policy),
            "--authority",
            "tester",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONUTF8": "1"},
        input="ready\n",
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
    assert (result.returncode, result.stdout) == (0, "ready\n"), result.stderr


def test_assignment_fact_does_not_grant_stdout(tmp_path):
    program = """drink mut value: Int
value = 7
drink exact: Int = value
pour exact
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, "when true => DENY\n"),
        code=2,
        output="",
        error="governance denied",
    )


def test_strict_still_requires_a_declaration_initializer(tmp_path):
    source = write(
        tmp_path / "strict.thirsty",
        "module job: strict\ndrink mut value: Int\nvalue = 1\n",
    )
    policy = write(tmp_path / "allow.tarl", "when true => ALLOW\n")
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "tester",
        code=1,
        output="",
        error="initialized",
    )
    launch(
        tmp_path,
        "build",
        source,
        "--policy",
        policy,
        code=1,
        output="",
        error="initialized",
    )
    assert not source.with_suffix(".js").exists()

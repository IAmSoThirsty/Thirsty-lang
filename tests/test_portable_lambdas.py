"""Anonymous callables use the same lexical, argument, and effect boundaries."""

import json

import pytest

from .test_branch_narrowing import check
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, policy_file, write


def test_inline_and_aliased_lambdas_preserve_their_call_shape(tmp_path):
    program = """glass apply(operation, first: Int, second: Int) {
    return operation(right: second, left: first)
}
drink subtract = glass(left: Int, right: Int = 1) -> Int { return left - right }
pour apply(subtract, 8, 3)
pour subtract(left: 9)
pour (glass(value: Int) -> Int { return value + 2 })(4)
"""
    source, artifact, policy = compile_program(tmp_path, program)
    run_both(tmp_path, source, artifact, policy, output="5\n8\n6\n")
    manifest = json.loads(
        source.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    entries = [entry for entry in manifest["functions"] if entry["name"] == "<lambda>"]
    assert [entry["span"][0] for entry in entries] == [4, 7]
    assert entries[0]["defaulted_parameters"] == ["right"]


def test_lambdas_keep_independent_live_captures_and_earlier_defaults(tmp_path):
    program = """glass counter(seed: Int) {
    drink mut value = seed
    drink step = 5
    return glass(start: Int = step, count: Int = start) -> Int {
        value = value + start + count
        return value
    }
}
drink one = counter(2)
drink two = counter(20)
pour one()
pour two(start: 2)
pour one(count: 3)
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="12\n24\n20\n")


def test_direct_lambda_binding_supports_local_recursion_and_shadowing(tmp_path):
    program = """drink work = 99
glass sum_to(n: Int) -> Int {
    drink work = glass(left: Int, total: Int = 0) -> Int {
        thirsty (left == 0) { return total }
        return work(total: total + left, left: left - 1)
    }
    return work(n)
}
pour sum_to(5)
pour work
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="15\n99\n")


def test_lambdas_in_collections_and_callbacks_capture_the_correct_iteration(tmp_path):
    program = """import "thirst::collections" as col
drink callbacks: Reservoir[Any] = []
for item in [3, 7] {
    push(callbacks, glass() -> Int { return item })
}
drink wrap = [glass(n: Int) -> Int { return n * 2 }]
pour callbacks[0]()
pour callbacks[1]()
pour col.map(wrap[0], [2, 4])
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="3\n7\n[4, 8]\n")


def test_anonymous_parameter_result_and_alias_contracts_at_runtime(tmp_path):
    program = """struct Row { value: Int }
struct Other { value: Int }
glass make() {
    drink Entry = Row
    return glass(rows: Reservoir[Entry]) -> Entry { return rows[0] }
}
drink read = make()
drink row = read([Row(4)])
pour row.value
drink wrong: Any = [Other(5)]
spillage { read(wrong) } error { pour "wrong row" }
drink scalar: Any = glass(amount: Int) -> Int { pour "unexpected body"; return amount }
drink incorrect: Any = "string"
spillage { scalar(incorrect) } error { pour "wrong scalar" }
drink implicit = glass() -> Int { "wrong result" }
spillage { implicit() } error { pour "wrong result" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="4\nwrong row\nwrong scalar\nwrong result\n",
    )


def test_nominal_decimal_contract_keeps_its_resolved_identity(tmp_path):
    program = """struct Decimal { value: Int }
struct Other { value: Int }
drink take: Any = glass(value: Decimal) -> Int { return value.value }
drink correct: Any = Decimal(4)
drink wrong: Any = Other(5)
drink explicit = glass() -> Decimal { return wrong }
drink implicit = glass() -> Decimal { wrong }
pour take(correct)
spillage { take(wrong) } error { pour "wrong argument" }
spillage { explicit() } error { pour "wrong explicit result" }
spillage { implicit() } error { pour "wrong implicit result" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="4\nwrong argument\nwrong explicit result\nwrong implicit result\n",
    )


def test_lowercase_primitive_annotations_preserve_contracts(tmp_path):
    program = """drink plus = glass(value: int = 2) -> int { return value + 1 }
drink dynamic: Any = plus
drink wrong: Any = "three"
pour plus()
spillage { dynamic(wrong) } error { pour "wrong argument" }
"""
    run_both(
        tmp_path, *compile_program(tmp_path, program), output="3\nwrong argument\n"
    )


def test_captured_collection_assignment_is_atomic_in_a_lambda(tmp_path):
    program = """glass make() {
    drink mut values: Reservoir[Int] = [4]
    return [
        glass(replacement) { values = replacement },
        glass() -> Int { return values[0] }
    ]
}
drink callbacks: Reservoir[Any] = make()
drink incompatible: Any = ["bad"]
spillage { callbacks[0](incompatible) } error { pour "refused" }
pour callbacks[1]()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="refused\n4\n")


@pytest.mark.parametrize(
    "program",
    [
        """glass make() { return glass() { pour "blocked" } }
glass restrict(factory) effects [] { return factory() }
drink escaped = restrict(make)
escaped()
""",
        """drink callback = glass() { pour "blocked" }
glass restrict(callback) effects [] { callback() }
restrict(callback)
""",
    ],
)
def test_anonymous_callables_intersect_creation_and_invocation_bounds(
    tmp_path, program
):
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        output="",
        error="declared bound",
    )


def test_lambda_created_under_an_imported_strict_caller_retains_strictness(tmp_path):
    worker = write(
        tmp_path / "worker.thirsty",
        "module worker: core\n"
        "glass make() { return glass() { drink pending\nreturn pending } }\n",
    )
    wrapper = write(
        tmp_path / "wrapper.thirsty",
        "module wrapper: strict\n"
        'import "worker.thirsty" as worker\n'
        "glass create() { return worker.make() }\n",
    )
    source = write(
        tmp_path / "program.thirsty",
        'import "wrapper.thirsty" as wrapper\n'
        "drink escaped = wrapper.create()\n"
        "escaped()\n",
    )
    policy = policy_file(tmp_path, worker, wrapper)
    launch(tmp_path, "build", source, "--policy", policy)
    run_both(
        tmp_path,
        source,
        source.with_suffix(".js"),
        policy,
        code=1,
        output="",
        error="requires 'pending' to be initialized",
    )


def test_recursive_lambda_uses_the_shared_depth_limit(tmp_path):
    program = """drink descend = glass(n: Int) -> Int {
    thirsty (n > 0) { return descend(n - 1) }
    return 0
}
spillage { descend(20) } error { pour "handler" }
"""
    source, artifact, policy = compile_program(tmp_path, program)
    for host, path in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            path,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-call-depth",
            "5",
            code=1,
            output="",
            error="call depth limit",
        )


def test_lambda_return_annotation_is_local_to_its_body(tmp_path):
    text = """glass typed_outer() -> Int {
    drink local = glass() -> String { return "ok" }
    return length(local())
}
pour typed_outer()
"""
    run_both(tmp_path, *compile_program(tmp_path, text), output="2\n")
    errors = check('drink wrong = glass() -> Int { return "text" }')
    assert [diagnostic.code for diagnostic in errors] == ["E023"]


def test_shadow_initializer_reads_the_existing_binding():
    assert not check(
        'drink value = "outer"\nthirsty (true) { drink value: String = value }\n'
    )
    errors = check(
        'drink value = "outer"\nthirsty (true) { drink value: Int = value }\n'
    )
    assert [item.code for item in errors] == ["E021"], errors


def test_compound_initializer_cannot_capture_the_binding_it_installs():
    errors = check(
        'drink value = "outer"\n'
        "thirsty (true) { drink value = (glass() { return value })() }\n"
    )
    assert "E013" in [item.code for item in errors], errors


def test_standalone_refuses_anonymous_functions_before_emitting(tmp_path):
    source = write(
        tmp_path / "standalone.thirsty", "drink callback = glass() { return 1 }\n"
    )
    launch(
        tmp_path,
        "build",
        source,
        "--target",
        "js",
        "--allow-governance-loss",
        code=1,
        output="",
        error="LambdaExpr",
    )
    assert not source.with_suffix(".js").exists()


@pytest.mark.parametrize(
    ("body", "expected", "found"),
    [
        ("return n", "String", "Int"),
        ("n + 2", "String", "Int"),
        ("drink local = n", "Int", "Void"),
        ("return;", "Int", "Void"),
        ('thirsty (yes) { return n }\n"fallback"', "Int", "String"),
        ("thirsty (yes) { return n }", "Int", "Void"),
        ('spillage { return n } error { "recovered" }', "Int", "String"),
        ('cleanup { return n } finally { return "done" }', "Int", "String"),
        ('times 0 { return "unreachable" }\nn', "String", "Int"),
        ('refill (true) { return n }\n"unreachable"', "String", "Int"),
    ],
)
def test_lambda_result_inference_rejects_incompatible_uses(body, expected, found):
    source = f"drink method = glass(n: Int, yes: Bool) {{ {body} }}\n"
    source += f"drink result: {expected} = method(5, true)"
    diagnostics = check(source)
    assert [item.code for item in diagnostics] == ["E021"], diagnostics
    assert found in diagnostics[0].message


def test_inferred_lambda_results_preserve_portable_completion(tmp_path):
    source = """drink convert = glass(number: Int) { number + 1 }
drink explicit = glass(number: Int) {
    return number
    "unreachable"
}
drink select = glass(flag: Bool) {
    thirsty (flag) { return 2 }
    7
}
drink static_branch = glass() {
    thirsty (true) { "chosen" } hydrated { 3 }
}
drink fallback = glass() {
    spillage { throw "ordinary" } error { 9 }
}
drink cleanup_return = glass() {
    cleanup { return "old" } finally { return 12 }
}
drink cleanup_implicit = glass() {
    cleanup { 11 } finally { "ignored" }
}
drink loop = glass() {
    refill (true) { return 8 }
}
drink repeat = glass() { times 2 { 6 } }
drink nested = glass() {
    glass local() -> String { return "inner" }
    drink make = glass() { return local() }
    make()
}
drink no_value = glass() { return; }
drink no_result: Void = no_value()
drink first: Int = convert(3)
drink second: Int = explicit(5)
drink chosen: Int = select(false)
drink static_value: String = static_branch()
drink recovery: Int = fallback()
drink after_cleanup: Int = cleanup_return()
drink implicit_cleanup: Int = cleanup_implicit()
drink loop_value: Int = loop()
drink repeated: Int = repeat()
drink inner_value: String = nested()
pour first
pour second
pour chosen
pour static_value
pour recovery
pour after_cleanup
pour implicit_cleanup
pour loop_value
pour repeated
pour inner_value
pour no_result == none
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="4\n5\n7\nchosen\n9\n12\n11\n8\n6\ninner\nTrue\n",
    )


def test_inferred_result_does_not_supply_a_declared_callable_contract(tmp_path):
    source = """drink number = glass(value: Int) { return value + 1 }
drink passthrough: Any = number
spillage {
    drink witnessed: Callable[Int, Int] = passthrough
    pour "unexpected witness"
}
error { pour "declared result required" }
pour number(4)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="declared result required\n5\n",
    )


def test_self_return_uses_the_provisional_signature_without_a_recursive_type(tmp_path):
    source = """drink bounce = glass(done: Bool) {
    thirsty (done) { return 7 }
    return bounce
}
drink again: Any = bounce(false)
pour again(true)
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="7\n")


@pytest.mark.parametrize(
    "call",
    [
        "(glass(amount) { return amount })(42)",
        "(glass(left, right = left) { return right })(left: 42)",
        '(glass(label, amount) { return amount })(amount: 42, label: "x")',
        "42 |> (glass(amount) { return amount })",
        "cascade (glass(amount) { return amount })(42)",
        "(glass(amount = 42) { return amount })()",
    ],
)
def test_direct_lambda_arguments_determine_the_checked_result(call):
    assert check(f"drink result: Int = {call}") == []
    diagnostics = check(f"drink result: String = {call}")
    assert [item.code for item in diagnostics] == ["E021"]


def test_direct_lambda_keeps_explicit_types_and_dynamic_arguments():
    assert [
        item.code
        for item in check(
            'drink result = (glass(amount: Int) { return amount })("wrong")'
        )
    ] == ["E021"]
    assert (
        check(
            "drink arg: Any = 42\n"
            "drink result: String = (glass(amount) { return amount })(arg)"
        )
        == []
    )
    assert (
        check('drink result: Int = (glass(amount = "default") { return amount })(2)')
        == []
    )


def test_inferred_direct_lambda_runs_on_both_hosts(tmp_path):
    source = """drink ordered: String = (glass(amount, label) {
    return label
})(label: "water", amount: 7)
drink copied: Int = (glass(left, right = left) { return right })(left: 7)
drink piped: Int = 2 |> (glass(value) { return value + 1 })
drink awaited: Int = cascade (glass(amount) { return amount })(4)
pour ordered
pour copied
pour piped
pour awaited
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="water\n7\n3\n4\n")

"""Lexical closures share execution and governance rules across both hosts."""

import json

import pytest

from .test_branch_narrowing import check
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, policy_file, write


def test_escaped_nested_functions_keep_separate_live_bindings_and_defaults(tmp_path):
    program = """glass counter(start: Int) {
    drink mut count = start
    glass add(step: Int = 2, copies: Int = step) -> Int {
        count = count + step + copies
        return count
    }
    count = count + 1
    return add
}
drink first = counter(10)
drink second = counter(20)
pour first()
pour second(copies: 2, step: 3)
pour first()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="15\n26\n19\n")


def test_nested_signature_supports_named_recursion_and_shadowed_parameters(tmp_path):
    program = """glass sum_to(n: Int) -> Int {
    glass sum_more(n: Int, total: Int = 0) -> Int effects [] {
        thirsty (n == 0) { return total }
        return sum_more(total: total + n, n: n - 1)
    }
    return sum_more(n)
}
glass make(seed: Int) {
    drink amount = 100
    glass compute(amount: Int = seed, increment: Int = amount) -> Int {
        return amount + increment
    }
}
drink calculation = make(7)
pour sum_to(5)
pour calculation()
pour calculation(amount: 4)
"""
    source, artifact, policy = compile_program(tmp_path, program)
    run_both(tmp_path, source, artifact, policy, output="15\n14\n8\n")
    report = json.loads(
        source.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    nested = next(entry for entry in report["functions"] if entry["name"] == "sum_more")
    assert nested["span"][:2] == [2, 5]
    assert nested["effect_bound"] == []
    assert nested["defaulted_parameters"] == ["total"]


def test_nested_functions_can_escape_branches_and_handlers(tmp_path):
    program = """glass choose(flag: Bool, value: Int) {
    thirsty (flag) {
        glass read() -> Int { return value }
    } hydrated {
        glass read() -> Int { return value + 1 }
    }
}
glass recover() {
    spillage { throw 7 } error (caught) {
        glass read() { return caught }
    }
}
drink first = choose(true, 5)
drink second = choose(false, 9)
drink third = recover()
pour first()
pour second()
pour third()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="5\n10\n7\n")


def test_loop_created_closures_capture_one_iteration_each(tmp_path):
    program = """drink callbacks: Reservoir[Any] = []
for item in [3, 7] {
    glass callback() -> Int { return item }
    push(callbacks, callback)
}
pour callbacks[0]()
pour callbacks[1]()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="3\n7\n")


def test_nested_assignment_checks_the_captured_binding_contract(tmp_path):
    program = """glass make_operations() {
    drink mut held: Reservoir[Int] = [4]
    glass replace(value) { held = value }
    glass read() -> Int { return held[0] }
    return [replace, read]
}
drink operations: Reservoir[Any] = make_operations()
drink good: Any = [8]
drink bad: Any = ["rejected"]
operations[0](good)
spillage { operations[0](bad) } error { pour "unchanged" }
pour operations[1]()
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="unchanged\n8\n")


def test_nested_signatures_use_the_defining_nominal_contract(tmp_path):
    program = """struct Row { value: Int }
struct Other { value: Int }
glass reader() {
    drink Entry = Row
    glass first(rows: Reservoir[Entry]) -> Int { return rows[0].value }
    return first
}
drink first = reader()
pour first([Row(4)])
drink wrong: Any = [Other(5)]
spillage { first(wrong) } error { pour "wrong nominal" }
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="4\nwrong nominal\n")


def test_exported_closure_retains_creation_time_effect_bound(tmp_path):
    library = write(
        tmp_path / "library.thirsty",
        'glass outside() { pour "blocked" }\n'
        "glass make() effects [] {\n"
        "    glass created() { outside() }\n"
        "    return created\n"
        "}\n",
    )
    source = write(
        tmp_path / "program.thirsty",
        'import "library.thirsty" as library\n'
        "drink escaped = library.make()\n"
        'cleanup { spillage { escaped() } error { pour "handler" } } '
        'finally { pour "finalizer" }\n',
    )
    policy = policy_file(tmp_path, library)
    launch(tmp_path, "build", source, "--policy", policy)
    run_both(
        tmp_path,
        source,
        source.with_suffix(".js"),
        policy,
        code=2,
        output="",
        error="declared bound",
    )


def test_unrestricted_closure_respects_the_invoking_callers_bound(tmp_path):
    program = """glass make() {
    glass callback() { pour "blocked" }
    return callback
}
glass restrictive(callback) effects [] { callback() }
drink escaped = make()
restrictive(escaped)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        output="",
        error="declared bound",
    )


def test_exported_closure_retains_inherited_strict_mode(tmp_path):
    worker = write(
        tmp_path / "worker.thirsty",
        "module worker: core\n"
        "glass make() {\n"
        "    glass read() { drink pending\nreturn pending }\n"
        "    return read\n"
        "}\n",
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


def test_nested_recursion_cannot_escape_the_host_call_depth_limit(tmp_path):
    program = """glass factory() {
    glass descend(n: Int) -> Int {
        thirsty (n > 0) { return descend(n - 1) }
        return 0
    }
    return descend
}
drink recurse = factory()
cleanup { spillage { recurse(20) } error { pour "handler" } } finally { pour "cleanup" }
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


@pytest.mark.parametrize(
    ("fragment", "diagnostic"),
    [
        ('glass read() { return seed }\ndrink seed = "later"', "E013"),
        ("drink shared = 1\nglass shared() { return 0 }", "E010"),
    ],
)
def test_nested_functions_reject_ambiguous_or_duplicate_bindings(fragment, diagnostic):
    errors = check(
        "glass shared() { return 0 }\n"
        "drink seed = 4\n"
        f"glass factory() {{\n{fragment}\n}}\n"
    )
    assert [item.code for item in errors] == [diagnostic], errors


def test_standalone_compiler_does_not_emit_nested_functions(tmp_path):
    source = write(
        tmp_path / "standalone.thirsty",
        "glass factory() { glass inner() { return 1 }\nreturn inner }\n",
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
        error="FunctionDecl",
    )
    assert not source.with_suffix(".js").exists()

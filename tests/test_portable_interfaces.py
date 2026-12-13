"""Nominal interface implementations on the reference and governed Node hosts."""

import shutil

import pytest

from tests.test_function_effect_bounds import compile_program, run_both
from tests.test_js_source_modules import build, launch, policy_file, run, write
from utf.thirsty_lang.cli import _check_source

DECLARE = "interface Convert { convert(value: Int) -> Int }\n"
WRITE = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_method_arity_names_the_member_and_locates_the_whole_call():
    source = DECLARE + "glass inspect_item(item: Convert) { return item.convert() }"
    _, errors, _ = _check_source(source)
    assert [(e.code, e.message, e.span) for e in errors] == [
        (
            "E030",
            "Call arity mismatch for item.convert (expected 1, got 0)",
            (2, 44, 2, 58),
        )
    ]


@pytest.mark.parametrize(
    ("body", "diagnostic"),
    [
        ("interface Empty {}", "at least one method"),
        ("interface Bad { call(); call() }", "duplicate method"),
        ("interface Bad { call(x: Int, x: Bool) }", "duplicate parameter"),
        ("glass nested() { interface Local { call() } }", "require module scope"),
        (
            "glass inspect_item(item: Convert) { return item.missing() }",
            "has no method",
        ),
        ("glass write(item: Convert) { item.convert = 1 }", "read-only"),
        (
            "glass wrong(value: String) -> Int { return 0 }\n"
            "drink instance: Convert = Convert(wrong)",
            "Type mismatch",
        ),
    ],
)
def test_checker_enforces_interface_declarations_and_access(body, diagnostic):
    _, errors, _ = _check_source(DECLARE + body)
    assert any(diagnostic.lower() in item.message.lower() for item in errors), errors


def test_typed_constructor_method_defaults_nominal_identity_and_early_checks(tmp_path):
    source = (
        DECLARE
        + """glass multiple(input: Any) -> Int {
    pour "invoked"
    return input * 3
}
interface Alternate { convert(value: Int) -> Int }
struct Report { operation: Convert }
drink make: Callable[Callable[Int, Int], Convert] = Convert
drink operation: Convert = make(multiple)
drink same = operation
drink different = new Convert(convert: multiple)
drink other: Any = Alternate(multiple)
drink raw: Any = operation
drink raw_value: Any = "invalid"
drink callback: Callable[Int, Int] = operation.convert
drink loose: Any = multiple
drink report = Report(operation)
drink shared: Any = [operation]
drink typed: Reservoir[Convert] = shared
glass narrow(value: String) -> Int { return 0 }
drink wrong: Any = narrow
glass declared_result() -> Convert { return other }
spillage { raw.convert(raw_value); pour "bad argument accepted" }
error { pour "argument refused" }
spillage { raw.convert = loose; pour "method replacement accepted" }
error { pour "replacement refused" }
spillage { drink bad: Convert = other; pour "other type accepted" }
error { pour "other type refused" }
spillage { shared[0] = other; pour "bad collection write accepted" }
error { pour "collection write refused" }
spillage { declared_result(); pour "bad return accepted" }
error { pour "return refused" }
spillage { Convert(wrong); pour "bad implementation accepted" }
error { pour "implementation refused" }
pour operation == same
pour operation == different
pour operation
pour report.operation.convert(value: 4)
pour callback(5)
pour typed[0] == operation
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + DENY),
        output=(
            "argument refused\nreplacement refused\nother type refused\n"
            "collection write refused\nreturn refused\nimplementation refused\n"
            "True\nFalse\n<Convert interface>\ninvoked\n12\ninvoked\n15\nTrue\n"
        ),
    )


def test_interface_constructor_alias_from_import_and_nominals_in_methods(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for portable interface contracts")
    root = tmp_path / "app"
    dependency = write(
        root / "protocol.thirsty",
        "interface Route { send(point: Point) -> Point }\n"
        "struct Point { distance: Int }\n"
        "glass advance(location: Point) -> Point { return Point(location.distance + 1) }\n",
    )
    entry = write(
        root / "app.thirsty",
        'import "protocol.thirsty" as protocol\n'
        'import "protocol.thirsty" as other\n'
        "drink Route = protocol.Route\n"
        "drink route = Route(protocol.advance)\n"
        "drink raw_point: Any = other.Point(1)\n"
        'spillage { route.send(raw_point); pour "wrong nominal" }\n'
        'error { pour "foreign Point refused" }\n'
        "pour route.send(protocol.Point(8)).distance\n",
    )
    policy = policy_file(root, dependency)
    artifact = build(root, entry, policy)
    for candidate in (entry, artifact):
        run(root, candidate, policy, output="foreign Point refused\n9\n")
    typed_source = entry.read_text(encoding="utf-8").replace(
        "drink route = ", "drink route: Route = "
    )
    typed = write(root / "typed.thirsty", typed_source)
    launch(root, "check", typed)
    run(root, build(root, typed, policy), policy, output="foreign Point refused\n9\n")


def test_recursive_interface_method_returns_its_nominal_type(tmp_path):
    source = """interface Link { next() -> Link }
glass repeat() -> Link { return Link(repeat) }
drink link: Link = repeat()
pour link.next().next()
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + DENY),
        output="<Link interface>\n",
    )


@pytest.mark.parametrize(
    "call",
    ["restrict(Convert(publish))", "drink escaped = create()\nescaped.convert(1)"],
)
def test_interface_dispatch_keeps_caller_and_constructor_effect_bounds(tmp_path, call):
    source = (
        DECLARE
        + """glass publish(input: Int) -> Int effects [write "stdout"] {
    pour "blocked"
    return input
}
glass restrict(operation: Convert) -> Int effects [] { return operation.convert(1) }
glass create() -> Convert effects [] { return Convert(publish) }
"""
        + call
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + DENY),
        code=2,
        output="",
        error="declared bound",
    )


def test_multiple_methods_use_the_declared_names(tmp_path):
    source = """interface Operations {
    plus(first: Int, second: Int) -> Int
    negate(value: Int) -> Int
}
glass add(x: Int, y: Int) -> Int { return x + y }
glass negative(n: Int) -> Int { return 0 - n }
drink operation = Operations(negate: negative, plus: add)
pour operation.plus(second: 18, first: 3)
pour operation.negate(value: 7)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, WRITE + DENY),
        output="21\n-7\n",
    )


def test_interface_object_is_outside_the_governed_data_context(tmp_path):
    source = (
        DECLARE
        + """glass identity(n: Int) -> Int { return n }
glass guarded(item: Convert) -> Int requires true {
    pour "entered"
    return item.convert(4)
}
guarded(Convert(identity))
"""
    )
    reference, artifact, policy = compile_program(
        tmp_path, source, "when true => ALLOW\n"
    )
    for host, entry, diagnostic in (
        ("run", reference, "unsupported or unregistered governed value"),
        ("run-js", artifact, "invalid governed entry context"),
    ):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "context-test",
            code=2,
            output="",
            error=diagnostic,
        )

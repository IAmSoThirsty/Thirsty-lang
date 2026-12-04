"""Typed callback boundaries on the reference host and compiled Node host."""

import shutil

import pytest

from tests.test_js_source_modules import build, policy_file, run, write
from utf.thirsty_lang.cli import _check_source


@pytest.fixture
def project(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for callback parity")
    directory = tmp_path / "application"
    directory.mkdir()
    return directory


@pytest.mark.parametrize(
    ("expression", "code"),
    [
        ('apply(double, "wrong")', "E021"),
        ("glass missing(cb: Callable[Int, Int]) -> Int { return cb() }", "E030"),
        ("glass named(cb: Callable[Int, Int]) -> Int { return cb(value: 1) }", "E901"),
        ("drink invalid: Callable[Float, Int] = double", "E021"),
    ],
)
def test_checked_callback_contract(expression, code):
    source = (
        "glass apply(cb: Callable[Int, Int], value: Int) -> Int { return cb(value) }\n"
        "glass double(value: Int) -> Int { return value * 2 }\n" + expression
    )
    _, errors, _ = _check_source(source)
    assert any(problem.code == code for problem in errors), errors


def test_callable_values_keep_identity_and_lexical_nominals(project):
    dependency = write(
        project / "operations.thirsty",
        "struct Point { x: Int }\n"
        "enum Status { Ready }\n"
        "drink state: Callable[String, Status] = Status\n"
        "drink maker: Callable[Int, Point] = Point\n"
        "glass wrap(cb: Callable[Int, Point]) -> Callable[Int, Point] { return cb }\n"
        "glass choose() -> Callable[Int, Point] { return wrap(maker) }\n"
        "glass x() -> Int { return choose()(14).x }\n"
        'glass ready() -> Bool { return state("Ready") == Status.Ready }\n',
    )
    entry = write(
        project / "entry.thirsty",
        'import "operations.thirsty" as ops\n'
        "glass double(value: Float = 0.0) -> Int { return 4 }\n"
        "glass apply(cb: Callable[Int, Float], value: Int) -> Float { return cb(value) }\n"
        "glass delegate(f: Callable[Callable[Int, Float], Int, Float]) -> Float {\n"
        "    return f(double, 2)\n"
        "}\n"
        "drink fallback = glass() -> Int { return 7 }\n"
        "glass defaulted(cb: Callable[Int] = fallback) -> Int { return cb() }\n"
        "drink cb: Callable[Int, Float] = double\n"
        "pour cb == double\n"
        "pour apply(cb, 2)\n"
        "pour delegate(apply)\n"
        "pour defaulted()\n"
        "pour ops.x()\n"
        "pour ops.ready()\n",
    )
    policy = policy_file(project, dependency)
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        run(project, target, policy, output="True\n4\n4\n7\n14\nTrue\n")


def test_dynamic_callable_mismatches_and_failed_writes(project):
    entry = write(
        project / "dynamic.thirsty",
        "glass good(value: Int) -> Int { return value }\n"
        "glass wrong(value: String) -> Int { return 0 }\n"
        "glass unknown(value: Int) { return value }\n"
        "glass accept(cb: Callable[Int, Int]) { pour cb(99) }\n"
        "drink incompatible: Any = wrong\n"
        "drink unannotated: Any = unknown\n"
        "drink intrinsic: Any = length\n"
        "drink shared: Any = [good]\n"
        "drink typed: Reservoir[Callable[Int, Int]] = shared\n"
        'spillage { accept(incompatible) } error { pour "parameter declined" }\n'
        'spillage { accept(unannotated) } error { pour "unknown result declined" }\n'
        'spillage { accept(intrinsic) } error { pour "native declined" }\n'
        "glass produce() -> Callable[Int, Int] { return incompatible }\n"
        'spillage { produce() } error { pour "return declined" }\n'
        'spillage { shared[0] = incompatible } error { pour "write declined" }\n'
        "glass refine() { drink conflict: Reservoir[Callable[Any, Int]] = shared }\n"
        'spillage { refine() } error { pour "conflicting alias declined" }\n'
        "pour typed[0](18)\n",
    )
    policy = write(
        project / "stdout.tarl",
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n',
    )
    expected = (
        "parameter declined\nunknown result declined\nnative declined\n"
        "return declined\nwrite declined\nconflicting alias declined\n18\n"
    )
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        run(project, target, policy, output=expected)


@pytest.mark.parametrize("restricted", [False, True])
def test_typed_callback_preserves_callers_effect_bounds(project, restricted):
    entry = write(
        project / "effects.thirsty",
        'glass publish() -> Void effects [write "stdout"] { pour "callback output"\n'
        "return none }\n"
        "glass restrict(cb: Callable[Void]) effects [] { cb() }\n"
        "drink cb: Callable[Void] = publish\n"
        + ("restrict(cb)\n" if restricted else "cb()\n"),
    )
    policy = write(
        project / "stdout.tarl",
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n',
    )
    artifact = build(project, entry, policy)
    for target in (entry, artifact):
        if restricted:
            run(project, target, policy, code=2, output="", error="declared bound")
        else:
            run(project, target, policy, output="callback output\n")


def test_reference_fountain_constructor_and_bound_method_callbacks(tmp_path):
    entry = write(
        tmp_path / "fountain.thirsty",
        "fountain Counter {\n"
        "    glass offset(self, value: Int = 1) -> Int { return value + 2 }\n"
        "}\n"
        "drink construct: Callable[Any] = Counter\n"
        "drink counter = construct()\n"
        "drink operation: Callable[Int, Int] = counter.offset\n"
        "drink raw: Any = counter.offset\n"
        'spillage { drink bad: Callable[String, Int] = raw } error { pour "declined" }\n'
        "pour operation(4)\n",
    )
    policy = write(
        tmp_path / "stdout.tarl",
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n',
    )
    run(tmp_path, entry, policy, output="declined\n6\n")

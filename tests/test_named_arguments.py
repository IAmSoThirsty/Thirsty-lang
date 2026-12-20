"""Named calls bind the declared signature after evaluating supplied arguments."""

import shutil

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.formatter import format_program

from .test_js_source_modules import launch, write

ALLOW = "when true => ALLOW\n"


def test_formatter_retains_named_order_and_type_checker_binds_by_name():
    code = (
        "struct Row { name: String total: Int }\n"
        "glass render(name: String, total: Int) -> String { return name }\n"
        'render(total: 8, name: "sales")\n'
        'new Row(total: 8, name: "sales")\n'
    )
    ast, errors, _ = cli._check_source(code)
    assert not errors
    formatted = format_program(ast)
    assert 'render(total: 8, name: "sales")' in formatted
    assert 'new Row(total: 8, name: "sales")' in formatted
    _, errors, _ = cli._check_source(formatted)
    assert not errors


@pytest.mark.parametrize(
    ("call", "diagnostic"),
    [
        ("run(value: 1, value: 2)", "duplicate named argument"),
        ("run(value: 1, 2)", "positional argument follows"),
        ('run("a", text: "b")', "multiple values for parameter"),
        ('run(value: 1, missing: "a")', "unknown named argument"),
        ('run(value: "a", text: "b")', "int"),
    ],
)
def test_invalid_named_calls_are_diagnosed(call, diagnostic):
    _, errors, _ = cli._check_source(
        "glass run(text: String, value: Int) { return text }\n" + call + "\n"
    )
    assert any(diagnostic in item.message.lower() for item in errors)


def test_missing_named_input_reports_the_parameter_count():
    _, errors, _ = cli._check_source(
        "glass run(text: String, value: Int) { return text }\nrun(value: 1)\n"
    )
    assert [(e.code, e.message) for e in errors] == [
        ("E030", "Call arity mismatch for run (expected 2, got 1)")
    ]


def test_callable_alternatives_keep_parameter_names():
    source = (
        "glass alpha(a: Int, b: Int) -> Int { return a }\n"
        "glass beta(x: Int, y: Int) -> Int { return x }\n"
        "drink selected = alpha or beta\n"
    )
    _, errors, _ = cli._check_source(source + "selected(1, 2)\n")
    assert not errors
    _, errors, _ = cli._check_source(source + "selected(b: 2, a: 1)\n")
    assert any("Unknown named argument" in item.message for item in errors)


def run_both(root, text, output, *, policy_text=ALLOW, code=0, error=None):
    if shutil.which("node") is None:
        pytest.skip("Node required for named-call verification")
    source = write(root / "call.thirsty", text)
    policy = write(root / "policy.tarl", policy_text)
    launch(root, "build", source, "--policy", policy)
    for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "example",
            output=output,
            code=code,
            error=error,
        )


def test_named_calls_evaluate_once_in_source_order(tmp_path):
    run_both(
        tmp_path,
        "glass mark(label: String) -> String { pour label; return label }\n"
        "glass combine(left: String, right: String) -> String effects [] { return left + right }\n"
        "drink alias = combine\n"
        'pour alias(right: mark("R"), left: mark("L"))\n'
        'pour combine("L", right: "R")\n',
        "R\nL\nLR\nLR\n",
    )


def test_dynamic_shape_errors_leave_callee_and_foreign_functions_unentered(tmp_path):
    run_both(
        tmp_path,
        "glass note(label: String) -> String { pour label; return label }\n"
        'glass consume(left, right) { pour "body" }\n'
        "drink alias: Any = consume\n"
        'spillage { alias("x", left: note("argument")) } error { pour "duplicate refused" }\n'
        'spillage { alias(missing: 1, right: 2) } error { pour "unknown refused" }\n'
        'spillage { alias(right: 2) } error { pour "missing refused" }\n'
        "drink native: Any = size\n"
        'spillage { native(items: [1]) } error { pour "foreign refused" }\n'
        "alias(right: 2, left: 1)\n",
        "argument\nduplicate refused\nunknown refused\nmissing refused\nforeign refused\nbody\n",
    )


def test_named_constructor_and_calls_across_modules(tmp_path):
    write(
        tmp_path / "reports.thirsty",
        "struct Report { label: String count: Int }\n"
        "glass delta(left: Int, right: Int) -> Int effects [] { return left - right }\n",
    )
    run_both(
        tmp_path,
        'import "reports.thirsty" as reports\n'
        "drink make = reports.Report\n"
        'drink row = make(count: 3, label: "ok")\n'
        "pour row.label\n"
        "pour reports.delta(right: row.count, left: 13)\n"
        "struct Local { left: Int right: Int }\n"
        "drink pair = new Local(right: 4, left: 9)\n"
        "pour pair.left - pair.right\n",
        "ok\n10\n5\n",
    )


def test_argument_denial_prevents_callee_and_finalizers(tmp_path):
    run_both(
        tmp_path,
        'glass blocked() { pour "blocked"; return 1 }\n'
        'glass receive(first, second) { pour "callee" }\n'
        'cleanup { spillage { receive(second: blocked(), first: 2) } error { pour "handler" } } '
        'finally { pour "finalizer" }\n',
        "",
        policy_text="when true => DENY\n",
        code=2,
        error="governance denied",
    )


def test_reference_binds_receivers_cascades_and_governed_predicates(tmp_path):
    source = write(
        tmp_path / "reference.thirsty",
        "module reference: governed\n"
        "fountain Box { data = 0\n"
        "    glass init(self, left: Int, right: Int) { this.data = left - right }\n"
        "    glass read(self, delta: Int) { return this.data + delta }\n"
        "}\n"
        "glass subtract(left: Int, right: Int) -> Int requires left > right { return left - right }\n"
        "drink box = new Box(right: 2, left: 7)\n"
        "drink method = box.read\n"
        "pour method(delta: 3)\n"
        "pour cascade subtract(right: 2, left: 9)\n"
        "drink lambda = glass(x: Int, y: Int) { return x - y }\n"
        "pour lambda(y: 1, x: 5)\n",
    )
    policy = write(tmp_path / "policy.tarl", ALLOW)
    launch(
        tmp_path,
        "run",
        source,
        "--policy",
        policy,
        "--authority",
        "example",
        output="8\n7\n4\n",
    )


@pytest.mark.parametrize("target", ["js", "llvm-ir"])
@pytest.mark.parametrize("unused", [False, True])
def test_unenforced_compatibility_targets_refuse_named_calls(tmp_path, target, unused):
    source = write(
        tmp_path / "call.thirsty",
        "glass sub(left: Int, right: Int) -> Int { return left - right }\n"
        + (
            "glass unused() -> Int { return sub(right: 2, left: 3) }\ndrink main = 7\n"
            if unused
            else "drink main = sub(right: 2, left: 3)\n"
        ),
    )
    launch(
        tmp_path,
        "build",
        source,
        "--target",
        target,
        "--allow-governance-loss",
        code=1,
        output="",
        error="named arguments",
    )

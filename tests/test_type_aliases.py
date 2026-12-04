"""Type aliases resolve statically and preserve contracts on both hosts."""

import shutil

import pytest

from tests.test_function_effect_bounds import compile_program, run_both
from tests.test_js_source_modules import (
    build,
    launch,
    policy_file,
    run,
    write,
)
from utf.thirsty_lang import Interpreter, TypeAliasDecl
from utf.thirsty_lang.ast import ExprStmt
from utf.thirsty_lang.cli import _check_source, _parse_source
from utf.thirsty_lang.formatter import format_program


@pytest.mark.parametrize(
    ("source", "diagnostic"),
    [
        ("type Label[T, T] = T", "duplicate parameter"),
        ("type Wrap[Int] = Int", "reserved type parameter"),
        ("type Dict = Int", "reserved type name"),
        ("type Name = TrueMissing", "unknown type name"),
        ("type Recursive[T] = Reservoir[Recursive[T]]", "unknown generic type"),
        ("type A = B\ntype B = Int", "unknown type name"),
        ("type O = Int\ntype O = String", "duplicate"),
        ("type Role = Int\nenum Role { Admin }", "duplicate"),
        ("type Store[T] = Reservoir[T]\ndrink items: Store = []", "requires 1"),
        ("type Count = Int\ndrink age: Count[Int] = 3", "requires 0"),
        ("drink count: Count = 1\ntype Count = Int", "unknown type name"),
        ("glass f() { type Count = Int; return 0 }", "module scope"),
        ("type Count = Int\npour Count", "Unknown identifier"),
        ('type Bag[T] = Reservoir[T]\ndrink bag: Bag[Int] = ["bad"]', "type mismatch"),
        (
            'type Number = Int\nstart("bad")\nglass start(n: Number) { return n }',
            "type mismatch",
        ),
    ],
)
def test_invalid_aliases_are_diagnosed(source, diagnostic):
    _, errors, _ = _check_source(source)
    assert any(diagnostic.lower() in error.message.lower() for error in errors), errors


def test_alias_formatter_and_contextual_keyword():
    source = """type  Entry [ T ] = Dict [ String , T ];
glass type(x: Entry[Int]) { return x["units"] }
pour type({"units": 12})
"""
    ast, errors, _ = _check_source(source)
    assert not errors
    assert isinstance(ast.stmts[0], TypeAliasDecl)
    formatted = format_program(ast)
    assert formatted.startswith("type Entry[T] = Dict[String, T];\n")
    ast, errors, _ = _check_source(formatted)
    assert not errors
    assert format_program(ast) == formatted


def test_formatter_preserves_list_expression_after_alias():
    ast, errors, _ = _check_source("type Code = Int;\n[1, 2]")
    assert not errors
    formatted = format_program(ast)
    reparsed, errors, _ = _check_source(formatted)
    assert not errors
    assert isinstance(reparsed.stmts[0], TypeAliasDecl)
    assert isinstance(reparsed.stmts[1], ExprStmt)
    assert format_program(reparsed) == formatted


def test_expanding_aliases_have_a_structural_budget():
    expansions = ["type Pair[T] = Result[T, T]", "type Level0 = Pair[Int]"]
    expansions.extend(f"type Level{i} = Pair[Level{i - 1}]" for i in range(1, 11))
    _, errors, _ = _check_source("\n".join(expansions))
    assert any("expansion exceeds" in error.message for error in errors), errors


def test_aliases_preserve_nominal_capture_and_nested_write_contracts(tmp_path):
    text = """enum Event { Waiting, Ready(quantity: Int) }
type Stored = Event
type Rows[T] = Reservoir[T]
type Registry[T] = Dict[String, Rows[T]]
struct Report { ref: Stored; rows: Registry[Int] }
enum Other { Waiting, Ready(quantity: Int) }
glass quantity(item: Stored) -> Int {
    match (item) as Event {
        case Waiting { return 0 }
        case Ready(amount) { return amount }
    }
}
glass select(Event: Any, item: Stored) -> Int {
    return quantity(item)
}
drink entries: Any = [7]
drink original = Event.Ready(3)
drink report = Report(original, {"units": entries})
drink wrong: Any = Other.Ready(9)
spillage { report.ref = wrong; pour "foreign accepted" }
error { pour "foreign refused" }
spillage { entries[0] = "bad"; pour "mutation accepted" }
error { pour "mutation refused" }
spillage { select(Other, wrong); pour "argument accepted" }
error { pour "argument refused" }
drink View: Reservoir[Int] = [8, 10]
type View = Int
drink selected: View = select(Other, original)
pour selected
pour View[0]
pour report.rows["units"][0]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="foreign refused\nmutation refused\nargument refused\n3\n8\n7\n",
    )


def test_callable_alias_validates_dynamic_callback_types(tmp_path):
    text = """type Callback[A, B] = Callable[A, B]
type Transform = Callback[Int, Int]
glass apply(fn: Transform, n: Int) -> Int effects [] { return fn(n) }
glass increment(n: Int) -> Int effects [] { return n + 1 }
glass wrong(n: String) -> String effects [] { return n }
drink opaque: Any = wrong
spillage { apply(opaque, 3); pour "bad callback" }
error { pour "callback refused" }
pour apply(increment, 3)
"""
    run_both(tmp_path, *compile_program(tmp_path, text), output="callback refused\n4\n")


@pytest.mark.parametrize(("quantity", "code"), [(4, 0), (3, 2)])
def test_alias_preserves_the_policy_visible_value(tmp_path, quantity, code):
    text = f"""enum Event {{ Ready(quantity: Int) }}
type Ticket = Event
glass inspect(ticket: Ticket) -> Int requires true ensures result == 42 {{
    return 42
}}
inspect(Event.Ready({quantity}))
"""
    rules = (
        'when action == "inspect" and ticket.variant == "Ready" and '
        "ticket.fields.quantity == 4 => ALLOW\n"
        "when true => DENY\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, text, rules),
        code=code,
        output="",
        error="denied" if code else None,
    )


def test_aliases_are_private_to_each_checked_source_module(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for source-module parity")
    project = tmp_path / "project"
    dependency = write(
        project / "calc.thirsty",
        "type Code = Int\nglass code(value: Code) -> Code { return value + 1 }\n",
    )
    source = write(
        project / "app.thirsty",
        'import "./calc.thirsty" as calc\n'
        "type Code[T] = Reservoir[T]\n"
        "drink row: Code[Int] = [calc.code(4)]\n"
        "pour row[0]\n",
    )
    policy = policy_file(project, dependency)
    artifact = build(project, source, policy)
    run(project, source, policy, output="5\n")
    run(project, artifact, policy, output="5\n")
    bad = write(
        project / "bad.thirsty",
        'import "./calc.thirsty" as calc\npour calc.Code\n',
    )
    launch(project, "check", bad, code=1, error="Code")


def test_unchecked_reference_does_not_skip_forward_alias_contracts():
    ast, errors, _ = _parse_source(
        "drink row: Rows[Int] = []\ntype Rows[T] = Reservoir[T]"
    )
    assert not errors
    with pytest.raises(TypeError, match="has not been declared"):
        Interpreter().interpret(ast)


def test_standalone_js_refuses_to_erase_alias_contracts(tmp_path):
    source = write(
        tmp_path / "program.thirsty",
        "type Rows = Reservoir[Int]\ndrink row: Rows = [1]",
    )
    launch(
        tmp_path,
        "build",
        source,
        "--allow-governance-loss",
        code=1,
        error="policy-bound JavaScript host",
    )
    assert not source.with_suffix(".js").exists()

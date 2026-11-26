"""Declared types guard named functions even when called through Any."""

import pytest

from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime

from . import test_runtime_mutable_contracts as reference
from .test_branch_narrowing import check
from .test_function_effect_bounds import compile_program, run_both
from .test_runtime_mutable_contracts import program, run

machine = reference.machine


def test_named_arguments_and_defaults_are_checked_before_the_body(tmp_path):
    source = """drink fallback: Any = false
glass add(left: int, right: int = left) -> int { return left + right }
glass publish(message: String = fallback) { pour message }
drink dynamic: Any = publish
pour add(left: 3)
pour add(right: 4, left: 2)
dynamic("accepted")
spillage { dynamic(false) } error { pour "wrong argument" }
spillage { dynamic() } error { pour "wrong default" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="6\n6\naccepted\nwrong argument\nwrong default\n",
    )


def test_scalar_failure_leaves_collection_arguments_unbound(tmp_path):
    source = """glass accept(values: Reservoir[Int], count: Int) { pour "unexpected body" }
drink raw: Any = [1]
drink dynamic: Any = accept
spillage { dynamic(raw, "bad") } error { pour "refused" }
raw[0] = "still free"
pour raw[0]
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="refused\nstill free\n"
    )


def test_nominal_argument_and_result_preserve_the_declaration(tmp_path):
    source = """struct Decimal { value: Int }
struct Other { value: Int }
glass take(value: Decimal) -> Int { return value.value }
drink valid: Any = Decimal(4)
drink invalid: Any = Other(5)
glass explicit() -> Decimal { return invalid }
glass implicit() -> Decimal { invalid }
drink dynamic: Any = take
pour dynamic(valid)
spillage { dynamic(invalid) } error { pour "wrong argument" }
spillage { explicit() } error { pour "wrong explicit result" }
spillage { implicit() } error { pour "wrong implicit result" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="4\nwrong argument\nwrong explicit result\nwrong implicit result\n",
    )


def test_return_check_runs_after_finalizers(tmp_path):
    source = """glass checked(value: Any) -> Int {
    cleanup { return value } finally { pour "finalized" }
}
pour checked(4)
spillage { checked("bad") } error { pour "wrong result" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="finalized\n4\nfinalized\nwrong result\n",
    )


def test_explicit_void_returns_must_be_none(tmp_path):
    assert any(
        error.code == "E023" for error in check("glass bad() -> Void { return 1 }")
    )
    source = """glass bare() -> Void {
    return
}
glass no_value() -> Void { return none }
glass dynamic(value: Any) -> Void { return value }
bare()
no_value()
dynamic(none)
spillage { dynamic(1) } error { pour "wrong result" }
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="wrong result\n")


def test_reference_governed_arguments_and_results_precede_predicates(machine, capsys):
    machine.attach_tarl(
        TarlRuntime(PolicyParser.parse("when true => ALLOW"))
    ).set_authority("type-test")
    tree = program("""glass observe() -> Bool { pour "predicate"; return true }
glass accept(value: Int) -> Int requires observe() {
    pour "body"
    return value
}
glass produce(value: Any) -> Int ensures observe() { return value }
""")
    machine.interpret(tree, mode="governed")
    with pytest.raises(TypeError, match="requires Int"):
        machine.env.get("accept")(True)
    with pytest.raises(TypeError, match="requires Int"):
        machine.env.get("produce")("bad")
    assert capsys.readouterr().out == ""
    assert machine.env.get("accept")(4) == 4
    assert machine.env.get("produce")(7) == 7
    assert capsys.readouterr().out.splitlines() == ["predicate", "body", "predicate"]


@pytest.mark.parametrize(
    "call",
    [
        'change("bad")',
        'new Box("bad")',
        'new Box(1).accept("bad")',
        'new Box(1).invalid("bad")',
    ],
)
def test_reference_morph_methods_and_initializer_validate_types(machine, call):
    run(
        machine,
        """morph change(value: Int) { return value }
fountain Box {
    glass init(self, value: Int) {}
    glass accept(self, value: Int) -> Int { return value }
    glass invalid(self, value: Any) -> Int { return value }
}
""",
    )
    with pytest.raises(TypeError, match="requires Int"):
        run(machine, call)


@pytest.mark.parametrize("bad_arguments", ['"bad", [1]', '1, ["bad"]'])
def test_constructor_checks_arguments_before_initializing_fields(
    machine, capsys, bad_arguments
):
    run(
        machine,
        """glass measure() -> Int { pour "field"; return 1 }
fountain Box {
    size: Int = measure()
    glass init(self, count: Int, values: Reservoir[Int]) { pour "init" }
}
""",
    )
    with pytest.raises(TypeError, match="requires Int"):
        run(machine, f"new Box({bad_arguments})")
    assert capsys.readouterr().out == ""
    assert run(machine, "new Box(1, [2]).size") == 1
    assert capsys.readouterr().out == "field\ninit\n"

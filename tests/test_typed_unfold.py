"""Typed unfold contracts stay lazy and follow shared producers across hosts."""

import pytest

from utf.thirsty_lang.cli import _check_source

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import write
from .test_unfold import ALLOW, IMPORT


@pytest.mark.parametrize(
    "body",
    [
        "for value in values { take_text(value) }",
        "drink bad: Reservoir[String] = [n for n in values]",
        'drink bad: Dict[String, String] = {"first": n for n in values}',
        "drink bad: Unfold[String] = values",
    ],
)
def test_checked_iteration_retains_the_declared_item_type(body):
    _, errors, _ = _check_source(
        IMPORT
        + "glass step(n: Int) { return [n, n + 1] }\n"
        + "glass take_text(text: String) { return text }\n"
        + "drink values: Unfold[Int] = iter.unfold(0, step)\n"
        + body
    )
    assert any("String" in error.format() for error in errors)


def test_contract_is_lazy_and_checks_items_through_earlier_alias(tmp_path):
    source = IMPORT + """drink mut calls = 0
glass step(n: Int) {
    calls = calls + 1
    thirsty (n == 0) { return [4, 1] }
    return ["wrong", n + 1]
}
drink producer = iter.unfold(0, step)
drink alias: Any = producer
drink typed: Unfold[Int] = producer
drink general: Unfold[Any] = typed
pour calls
for item in typed { pour item; break }
pour calls
spillage { for item in alias { pour item } }
error { pour "item rejected" }
pour calls
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="0\n4\n1\n4\nitem rejected\n3\n",
    )


def test_conflicting_contract_rolls_back_a_struct_construction(tmp_path):
    source = IMPORT + """struct Pair {
    first: Unfold[Int]
    second: Unfold[String]
}
glass step(n: Int) {
    thirsty (n > 0) { return none }
    return ["valid", n + 1]
}
drink raw: Any = iter.unfold(0, step)
spillage { Pair(raw, raw); pour "unexpected" }
error { pour "conflict rejected" }
drink text: Unfold[String] = raw
spillage { drink incompatible: Unfold[Int] = raw; pour "unexpected" }
error { pour "existing contract kept" }
pour ([item for item in text])[0]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="conflict rejected\nexisting contract kept\nvalid\n",
    )


def test_nested_producer_and_mutable_item_contracts_refine_aliases(tmp_path):
    source = IMPORT + """drink items: Any = [3]
glass step(n: Int) {
    thirsty (n > 0) { return none }
    return [items, n + 1]
}
drink raw = iter.unfold(0, step)
drink earlier: Reservoir[Unfold] = [raw]
drink typed: Reservoir[Unfold[Reservoir[Int]]] = earlier
for item in earlier[0] { pour item[0] }
spillage { items[0] = "wrong"; pour "unexpected" }
error { pour "mutation refused" }
items[0] = 7
for item in typed[0] { pour item[0] }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="3\nmutation refused\n7\n",
    )


def test_forged_typed_producer_is_rejected_even_without_an_import(tmp_path):
    source = """glass consume(values: Unfold[Int]) { return values }
drink counterfeit: Any = {"payload": [1]}
spillage { consume(counterfeit); pour "unexpected" }
error { pour "counterfeit refused" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="counterfeit refused\n",
    )


def test_typed_source_module_return_restricts_untyped_consumption(tmp_path):
    write(
        tmp_path / "factory.thirsty",
        IMPORT + """glass step(n: Int) { return ["wrong", n + 1] }
glass make() -> Unfold[Int] { return iter.unfold(0, step) }
""",
    )
    source = """import "factory.thirsty" as factory
drink values: Any = factory.make()
spillage { for item in values { pour "unexpected" } }
error { pour "return contract kept" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="return contract kept\n",
    )


def test_deferred_typed_pull_preserves_effect_bounds(tmp_path):
    source = IMPORT + """glass step(n: Int) effects [write "stdout"] {
    pour "unexpected"
    return [n, n + 1]
}
glass make() -> Unfold[Int] effects [] { return iter.unfold(0, step) }
drink values = make()
spillage { for item in values {} } error { pour "caught" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        code=2,
        output="",
        error="governance denied",
    )

"""Stable fountain factories use the initializer's lexical signature."""

import pytest

from utf.thirsty_lang.cli import _parse_source
from utf.thirsty_lang.js_modules import check_source_types, compile_source_closure

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write
from .test_value_choice_conformance import inspect_source

BOX = """fountain Box {
    glass init(self, amount: Int, label: String = "a") {}
}
drink make = Box
drink alias = make
"""


@pytest.mark.parametrize(
    ("call", "code", "detail"),
    [
        ('Box("invalid")', "E021", "String"),
        ("new Box()", "E030", "expected 1 to 2"),
        ("make(amount: 2, label: 1)", "E021", "String"),
        ('"bad" |> Box', "E021", "Int"),
        ('"bad" | make', "E021", "Int"),
        ('"bad" -> alias', "E021", "Int"),
        ("Box(2, 3, 4)", "E030", "got 3"),
        ("make(unknown: 2)", "E901", "unknown"),
        ("alias(self: 2)", "E901", "self"),
        ("new alias(1, amount: 2)", "E901", "amount"),
        ('make(label: "missing")', "E901", "amount"),
        ('new alias("bad")', "E021", "Int"),
    ],
)
def test_known_fountain_arguments_are_checked(call, code, detail):
    _, _, errors = inspect_source(BOX + call)
    assert [error.code for error in errors] == [code]
    assert detail in errors[0].message


@pytest.mark.parametrize(
    "call", ["Empty(1)", "new Empty(1)", "1 |> Empty", "1 -> Empty"]
)
def test_implicit_empty_initializer_has_no_parameters(call):
    _, _, errors = inspect_source("fountain Empty {}\n" + call)
    assert [error.code for error in errors] == ["E030"]
    assert "expected 0" in errors[0].message


@pytest.mark.parametrize(
    "source",
    [
        'glass open() { return new Box("x") }\n' + BOX,
        'fountain Row { glass init(amount: Int) {} }\nRow("x")',
        "fountain Row { glass init(self) {} }\nRow(1)",
        'fountain Row { glass init(self, n: Int) { new Row("bad") } }',
        'fountain Row { cell = Row("bad")\n glass init(self, n: Int) {} }',
        "glass nested() {\n" + BOX + 'return new make("x")\n}',
        "fountain Row { glass init(self, other: Row) {} }\nRow(1)",
        "fountain Item {}\ndrink ItemType = Item\n"
        "fountain Bin { glass init(self, item: ItemType) {} }\nBin(1)",
    ],
)
def test_forward_recursive_nested_and_aliased_annotations(source):
    _, _, errors = inspect_source(source)
    assert len(errors) == 1 and errors[0].code in {"E021", "E030"}


@pytest.mark.parametrize("label", ["ItemType", "Second"])
@pytest.mark.parametrize("argument", ["1", "new Item()"])
def test_forward_body_uses_aliases_visible_to_the_initializer(label, argument):
    source = f"""fountain Item {{}}
glass make() {{ return Bin({argument}) }}
drink ItemType = Item
drink Second = ItemType
fountain Bin {{ glass init(self, item: {label}) {{}} }}
make()
"""
    _, _, errors = inspect_source(source)
    assert [e.code for e in errors] == (["E021"] if argument == "1" else [])


def test_forward_signature_does_not_expose_later_aliases_to_expressions():
    _, _, errors = inspect_source(
        "fountain Item {}\nglass make() { return ItemType() }\n"
        "drink ItemType = Item\nfountain Bin { glass init(self, item: ItemType) {} }"
    )
    assert [e.code for e in errors] == ["E013"]
    assert "Deferred use of 'ItemType'" in errors[0].message


@pytest.mark.parametrize(
    ("binding", "diagnostic"),
    [("drink mut Alias = Item", "E901"), ("drink Alias: Any = Item", "E026")],
)
def test_forward_signature_requires_a_stable_type_binding(binding, diagnostic):
    source = (
        "fountain Item {}\nglass make() { return Bin(1) }\n"
        + binding
        + "\nfountain Bin { glass init(self, item: Alias) {} }\nmake()"
    )
    _, _, errors = inspect_source(source)
    assert [e.code for e in errors] == [diagnostic]


def test_forward_initializer_keeps_imported_declaration_identity(tmp_path):
    write(tmp_path / "models.thirsty", "fountain Item {}\n")
    text = """import "models.thirsty" as models
fountain Item {}
glass make() { return Bin(new Item()) }
drink namespace = models
drink External = namespace.Item
fountain Bin { glass init(self, item: External) {} }
make()
"""
    entry = write(tmp_path / "main.thirsty", text)
    program, errors, _ = _parse_source(text)
    assert not errors
    _, modules = compile_source_closure(entry, program, _parse_source)
    with pytest.raises(ValueError, match="E021"):
        check_source_types(modules)


def test_invalid_nested_input_reports_element_and_enclosing_argument():
    _, _, errors = inspect_source(
        'fountain Row { glass init(self, values: Reservoir[Int]) {} }\nRow(["x"])'
    )
    assert [(e.code, e.span[:2]) for e in errors] == [
        ("E021", (2, 6)),
        ("E021", (2, 5)),
    ]


def test_initializer_annotation_errors_only_report_once():
    _, _, errors = inspect_source("fountain Box { glass init(self, n: Missing) {} }")
    assert [error.code for error in errors] == ["E026"]


def test_caller_shadowing_does_not_rebind_the_initializer_type():
    model = """fountain Item {}
fountain Bin { glass init(self, item: Item) {} }
glass use(real: Item) {
    fountain Item {}
    Bin(real)
    new Bin(new Item())
}
"""
    _, _, errors = inspect_source(model)
    assert [e.code for e in errors] == ["E021"]
    assert errors[0].span[0] == 6


@pytest.mark.parametrize("call", ["inventory.Bin(1)", "new Make(1)", "1 |> Make"])
def test_module_exports_retain_the_original_initializer(tmp_path, call):
    write(
        tmp_path / "models.thirsty",
        "fountain Item {}\nfountain Bin { glass init(self, item: Item) {} }\n"
        "drink Export = Bin\n",
    )
    text = (
        'import "models.thirsty" as inventory\ndrink Make = inventory.Export\n' + call
    )
    entry = write(tmp_path / "main.thirsty", text)
    program, errors, _ = _parse_source(text)
    assert not errors
    _, modules = compile_source_closure(entry, program, _parse_source)
    with pytest.raises(ValueError, match="E021"):
        check_source_types(modules)


def test_build_rejects_bad_factory_calls_without_emitting_artifacts(tmp_path):
    source = write(tmp_path / "fail.thirsty", BOX + 'make(label: "missing")\n')
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    launch(tmp_path, "build", source, "--policy", policy, code=1, error="amount")
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()


def test_named_arguments_defaults_and_pipelines_on_both_hosts(tmp_path):
    source = """fountain Ticket {
    number: Int = 0
    glass init(self, base: Int, offset: Int = 1) {
        this.number = base + offset
    }
}
drink issue = Ticket
drink first: Ticket = new Ticket(offset: 3, base: 4)
drink nextTicket = 9 |> issue
pour first.number
pour nextTicket.number
drink more: Ticket = issue(7)
pour more.number
drink viaAlias: Ticket = new issue(10)
pour viaAlias.number
drink arrow: Ticket = 12 -> Ticket
pour arrow.number
drink implicit: Ticket = 14 | issue
pour implicit.number
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="7\n10\n8\n11\n13\n15\n"
    )


def test_explicit_any_and_mutable_factories_still_check_at_runtime(tmp_path):
    source = BOX + """drink dynamic: Any = Box
drink mut current = Box
spillage { dynamic("bad") } error { pour "denied type" }
spillage { new current() } error { pour "denied arity" }
spillage { "bad" |> current } error { pour "denied pipe" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="denied type\ndenied arity\ndenied pipe\n",
    )


ITEM = """fountain Item {}
drink Factory = Item
fountain Bin { glass init(self, item: Item) {} }
glass consume(value: Item) {}
"""


@pytest.mark.parametrize(
    "statement",
    [
        "drink item: Item = Item",
        "drink mut cell: Item = Item()\ncell = Factory",
        "drink count: Int = Factory",
        "Bin(Factory)",
        "consume(value: Item)",
        "Factory |> Bin",
        "Factory |> consume",
        "glass bad(value: Item = Factory) {}",
        "fountain Table { drink cell: Item = Factory }",
        "drink items: Reservoir[Item] = [Factory]",
        'drink index: Dict[String, Item] = {"first": Item}',
        'drink index: Dict[String, Item] = {}\nindex["first"] = Factory',
        "drink index: Dict[String, Int] = {}\ndrink v = index[Factory]",
        "drink items: Reservoir[Item] = [Factory for i in [1]]",
        'drink index: Dict[String, Item] = {"first": Factory for i in [1]}',
        "drink bad: Callable[Int, Any] = Factory",
        "drink bad: Callable[Item] = Factory",
    ],
)
def test_factory_value_rejected_at_typed_boundary(statement):
    _, _, errors = inspect_source(ITEM + statement)
    assert errors and all(error.code == "E021" for error in errors)
    assert "Constructor[Item]" in errors[0].message


@pytest.mark.parametrize(
    "statement",
    [
        "glass bad() -> Item { return Factory }",
        "glass* bad() -> Unfold[Item] { yield Item }",
    ],
)
def test_factory_value_rejected_on_return_or_yield(statement):
    _, _, errors = inspect_source(ITEM + statement)
    assert [e.code for e in errors] == ["E023"]
    assert "Constructor[Item]" in errors[0].message


@pytest.mark.parametrize(
    "value", ["pkg.Factory", 'pkg["Factory"]', "Alias", "other.Factory"]
)
def test_source_factory_values_are_checked_before_artifact_emission(tmp_path, value):
    write(tmp_path / "models.thirsty", "fountain Unit {}\ndrink Factory = Unit\n")
    text = (
        'import "models.thirsty" as pkg\n'
        "drink other = pkg\ndrink Alias = other.Factory\n"
        f"drink value: Alias = {value}\n"
    )
    source = write(tmp_path / "main.thirsty", text)
    policy = write(tmp_path / "policy.tarl", "when true => DENY\n")
    launch(
        tmp_path, "build", source, "--policy", policy, code=1, error="Constructor[Unit]"
    )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()


def test_factory_callback_checks_definition_scope_and_input_variance():
    _, _, errors = inspect_source(
        ITEM + "glass f() {\n"
        "fountain Item {}\n"
        "drink bad: Callable[Item, Any] = Bin\n"
        "drink tooWide: Callable[Any, Any] = Bin\n}"
    )
    assert [e.code for e in errors] == ["E021", "E021"]
    assert all("Constructor[Bin]" in e.message for e in errors)


def test_factory_checks_preserve_shadowing_callbacks_and_dynamic_storage(tmp_path):
    source = ITEM + """drink make: Callable[Any] = Factory
drink pack: Callable[Item, Any] = Bin
drink item: Item = make()
pack(item)
glass accept(Factory: Item) { drink valid: Item = Factory }
accept(Item())
drink values: Reservoir[Item] = [Factory for Factory in [Item()]]
drink mut selected = Item
selected = Bin
drink stored = [Item for n in [1]]
stored[0] = Bin
drink a: Bin = selected(item)
drink b: Bin = stored[0](item)
drink erased: Any = Item
spillage { Bin(erased) } error { pour "denied" }
pour values[0]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="denied\n<Item fountain>\n",
    )

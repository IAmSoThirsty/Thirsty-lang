"""Fountains must preserve receiver identity, types, and TARL scope across hosts."""

import json

import pytest

from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.cli import _check_source, _parse_source, _transpile_to_js
from utf.thirsty_lang.governed_values import NATIVE_MARKER, NATIVE_PROFILE
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.js_governed import decode_governed_snapshot
from utf.thirsty_lang.js_modules import check_source_types, compile_source_closure

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import build, policy_file, run, write

ALLOW_OUTPUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_constructor_argument_contracts_precede_field_initialization(tmp_path):
    source = """glass allocate() effects [write "stdout"] {
    pour "field initialized"
    return 3
}
drink start = 99
fountain Meter {
    drink base: Int = allocate()
    drink label: Int = start
    glass init(self, start: Int = 7, offset: Int = start + 1) effects [] {
        self.base = offset
    }
    glass read(self, added: Int = this.base) -> Int effects [] {
        return self.base + added
    }
}
drink ctor = Meter
drink invalid: Any = "bad"
spillage { ctor(invalid); pour "accepted" } error { pour "rejected" }
spillage { ctor(offset: invalid); pour "accepted" } error { pour "default rejected" }
drink first = new Meter(start: 10)
drink second = ctor(offset: 20)
drink read: Callable[Int, Int] = first.read
pour read(3)
pour first.read()
pour second.read()
pour first.label
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        output="rejected\ndefault rejected\nfield initialized\nfield initialized\n14\n22\n40\n99\n",
    )


def test_instance_identity_and_late_bound_receivers(tmp_path):
    source = """glass factory(delta: Int) {
    fountain Meter {
        drink value: Int = delta
        drink seed: Int = this.value + 1
        drink extra
        glass read(self) -> Int effects [] {
            fountain Double {
                drink extra: Int = self.seed
                glass result() -> Int effects [] { return this.extra + delta }
            }
            drink double = new Double()
            return double.result() + this.value
        }
    }
    return new Meter()
}
drink a = factory(5)
drink alias = a
drink b = factory(5)
drink callback = alias.read
pour a == alias
pour a == b
pour alias.read == a.read
pour a.extra
pour a
pour callback()
a.value = 80
pour callback()
spillage { a.value = "wrong" } error { pour "typed field rejected" }
spillage { a.read = callback } error { pour "method write rejected" }
pour a.value
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        output="True\nFalse\nFalse\nNone\n<Meter fountain>\n16\n91\ntyped field rejected\nmethod write rejected\n80\n",
    )


@pytest.mark.parametrize("explicit_receiver", [True, False], ids=["self", "this"])
@pytest.mark.parametrize("approved", [True, False])
def test_policy_observes_the_bound_receiver_and_preconditions(
    tmp_path, explicit_receiver, approved
):
    explicit = "self, " if explicit_receiver else ""
    receiver = "self" if explicit_receiver else "this"
    source = f"""fountain Wallet {{
    drink label: String = "approved"
    glass pay({explicit}amount: Int) -> Int effects []
        requires amount > 0 ensures result == amount {{
        return amount
    }}
}}
drink wallet = new Wallet()
drink payment = wallet.pay
thirsty (payment(amount: 5) != 5) {{ throw "wrong result" }}
"""
    label = "approved" if approved else "rejected"
    policy = (
        f'when action == "pay" and {receiver}.fields.label == "{label}" => ALLOW\n'
        + DENY
    )
    path, artifact, rules = compile_program(tmp_path, source, policy)
    if approved:
        run_both(tmp_path, path, artifact, rules, output="")
    else:
        run_both(
            tmp_path,
            path,
            artifact,
            rules,
            code=2,
            output="",
            error="Governance denied",
        )


@pytest.mark.parametrize("requires", [True, False], ids=["entry", "exit"])
def test_fountain_contract_denial_cannot_be_caught(tmp_path, requires):
    entry, exit = ("false", "true") if requires else ("true", "false")
    source = f"""fountain Wallet {{
    glass pay(self, amount: Int) -> Int effects []
        requires {entry} ensures {exit} {{
        return amount
    }}
}}
drink wallet = new Wallet()
spillage {{ wallet.pay(5) }} error {{ pour "caught" }}
pour "continued"
"""
    rules = 'when action == "pay" => ALLOW\n' + ALLOW_OUTPUT + DENY
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, rules),
        code=2,
        output="",
        error="Governance denied",
    )


def test_fountain_from_local_source_owns_its_methods_and_exports(tmp_path):
    dependency = write(
        tmp_path / "numbers.thirsty",
        """drink offset = 7
fountain Series {
    drink start: Int = offset
    glass* values(self, count: Int = 2) -> Unfold[Int] effects [] {
        yield self.start
        thirsty (count > 1) { yield self.start + 1 }
    }
}
""",
    )
    std = write(
        tmp_path / "program.thirsty",
        """import "numbers.thirsty" as numbers
fountain Series { start: Int = 21 }
drink series = numbers.Series()
drink read_values = series.values
pour [n for n in read_values(count: 1)]
pour new Series().start
""",
    )
    rules = policy_file(tmp_path, dependency)
    artifact = build(tmp_path, std, rules)
    output = "[7]\n21\n"
    run(tmp_path, std, rules, output=output)
    run(tmp_path, artifact, rules, output=output)
    code = artifact.read_text(encoding="utf-8")
    assert '"fountain:Series@0:2:1"' in code
    assert '"fountain:Series@1:2:1"' in code


@pytest.mark.parametrize("initializer", [False, True], ids=["method", "constructor"])
def test_defaults_cannot_dispatch_a_generator_effect(tmp_path, initializer):
    method = "init" if initializer else "later"
    call = "new Series()" if initializer else "new Series().later()"
    source = f"""glass* emit() -> Unfold[Int] effects [write "stdout"] {{
    pour "denied default"
    yield 1
}}
drink sequence = emit()
fountain Series {{
    glass {method}(values = [item for item in sequence]) effects [write "stdout"] {{
        return values
    }}
}}
{call}
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        code=2,
        output="",
        error="declared bound",
    )


def test_duplicate_fountain_fields_are_rejected_before_either_host_runs():
    _, errors, _ = _check_source("fountain Duplicate { value: Int; value: Int }")
    assert any(error.code == "E010" and "'value'" in error.message for error in errors)

    program, errors, _ = _check_source("fountain Duplicate { value: Int }")
    assert not errors, errors
    declaration = program.stmts[0]
    declaration.fields.append(declaration.fields[0])
    with pytest.raises(TypeError, match="Duplicate fountain field"):
        Interpreter().interpret(program)
    with pytest.raises(ValueError, match="unambiguous fountain members"):
        _transpile_to_js(program, policy=DENY)


def test_governed_node_validates_the_fountain_native_witness():
    marker = {
        "profile": NATIVE_PROFILE,
        "kind": "fountain",
        "name": "Wallet",
        "scope_id": "0" * 32,
        "declaration_id": "fountain:Wallet@0:1:1",
    }
    value = {NATIVE_MARKER: marker, "fields": {"label": "valid"}}
    assert decode_governed_snapshot(json.dumps({"this": value}))["this"] == value
    for invalid in (
        {**value, "methods": {}},
        {**value, "fields": []},
        {**value, NATIVE_MARKER: {**marker, "scope_id": "foreign"}},
    ):
        with pytest.raises(ValueError, match="Invalid governed native"):
            decode_governed_snapshot(json.dumps({"this": invalid}))


_NAMED_FOUNTAINS = """fountain Cell { value: Int = 7 }
fountain Other { value: Int = 7 }
type Slot = Cell
drink Maker = Cell
drink mut failures: Int = 0
drink mut entered: Int = 0
glass build() -> Maker { return new Cell() }
glass foreign() -> Any { return new Other() }
glass bad_return() -> Cell { return foreign() }
glass accept(item: Slot) -> Cell {
    entered = entered + 1
    return item
}
drink callback: Callable[Cell, Cell] = accept
drink mut cell: Cell = callback(build())
drink slots: Reservoir[Cell] = [cell]
drink alias: Any = slots
spillage { cell = foreign() } error { failures = failures + 1 }
spillage { alias[0] = foreign() } error { failures = failures + 1 }
spillage { callback(foreign()) } error { failures = failures + 1 }
spillage { bad_return() } error { failures = failures + 1 }
pour [cell.value, slots[0].value, entered, failures]
"""


def test_named_fountains_guard_annotations_and_writes_on_both_hosts(tmp_path):
    run_both(
        tmp_path,
        *compile_program(tmp_path, _NAMED_FOUNTAINS, ALLOW_OUTPUT + DENY),
        output="[7, 7, 1, 4]\n",
    )


def test_shadowed_fountain_contracts_use_the_lexical_declaration(tmp_path):
    text = """fountain Cell { value: Int = 7 }
glass inner(outer: Any) -> Int {
    fountain Cell { value: Int = 9 }
    glass take(item: Cell) -> Int { return item.value }
    drink mut rejected = 0
    spillage { take(outer) } error { rejected = 1 }
    return take(new Cell()) + rejected
}
pour inner(new Cell())
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text, ALLOW_OUTPUT + DENY),
        output="10\n",
    )


def test_imported_fountain_alias_keeps_the_defining_module_identity(tmp_path):
    for file in ("first.thirsty", "second.thirsty"):
        write(
            tmp_path / file,
            "fountain Cell { value: Int = 3 }\n"
            "glass make() -> Cell { return new Cell() }\n"
            'drink Label = "untyped"\n',
        )
    text = """import "first.thirsty" as first
import "second.thirsty" as second
drink established = first
drink ImportedCell = established.Cell
drink LocalCell = ImportedCell
drink OtherCell = second.Cell
drink Int = first.Label
drink number: Int = 0
glass accept(item: LocalCell) -> Int { return item.value }
glass foreign() -> Any { return second.make() }
drink mut rejected = 0
spillage { accept(foreign()) } error { rejected = 1 }
drink mut chosen = first
drink erased: Any = second
chosen = erased
drink snapshot = chosen
drink actual: OtherCell = snapshot.Cell()
pour [accept(first.make()), rejected, actual.value + number]
"""
    entry, artifact, policy = compile_program(tmp_path, text)
    run_both(tmp_path, entry, artifact, policy, output="[3, 1, 3]\n")
    denied = write(tmp_path / "deny-import.tarl", DENY)
    run(tmp_path / "project", entry, denied, code=2, output="", error="first.thirsty")


@pytest.mark.parametrize(
    ("export", "expected_error"),
    [
        ("drink Value = 3", "does not name an imported nominal type"),
        (
            "fountain Cell {}\ndrink mut slot = Cell\ndrink Value = slot",
            "does not name an immutable imported fountain",
        ),
    ],
)
def test_reference_requires_an_imported_annotation_to_name_a_type(
    tmp_path, export, expected_error
):
    module = write(tmp_path / "values.thirsty", export + "\n")
    entry = write(
        tmp_path / "main.thirsty",
        'import "values.thirsty" as values\n'
        "drink Alias = values.Value\n"
        "drink member: Alias = 3\n"
        "pour member\n",
    )
    run(
        tmp_path / "project",
        entry,
        policy_file(tmp_path, module),
        code=1,
        output="",
        error=f"'Alias' {expected_error}",
    )


def test_imported_nominal_aliases_preserve_other_constructor_types(tmp_path):
    write(
        tmp_path / "models.thirsty",
        """struct Row { value: Int }
enum Notice { Ready(value: Int) }
interface Action { apply(value: Int) -> Int }
glass add(value: Int) -> Int { return value + 1 }
""",
    )
    text = """import "models.thirsty" as models
drink LocalRow = models.Row
drink LocalNotice = models.Notice
drink LocalAction = models.Action
drink row: LocalRow = models.Row(4)
drink notice: LocalNotice = models.Notice.Ready(11)
drink action: LocalAction = models.Action(models.add)
pour row.value
pour action.apply(5)
"""
    run_both(tmp_path, *compile_program(tmp_path, text), output="4\n6\n")


@pytest.mark.parametrize(
    ("text", "diagnostic"),
    [
        (
            "fountain First {}\nfountain Second {}\n"
            "glass bad() -> First { return new Second() }",
            "E023",
        ),
        (
            "fountain Cell {}\ndrink cell = new Cell()\ndrink same: cell",
            "names an instance",
        ),
        (
            "fountain Cell {}\ndrink mut Maker = Cell\ndrink item: Maker",
            "is mutable",
        ),
    ],
)
def test_fountain_annotations_reject_other_declarations_instances_and_mutable_aliases(
    text, diagnostic
):
    program, parse_issues, _ = _parse_source(text)
    assert not parse_issues
    failures = Checker().check_all(program)
    assert any(diagnostic in issue.format() for issue in failures)


def test_constructors_loaded_from_mutable_storage_remain_dynamic(tmp_path):
    source = """fountain First { value: Int = 1 }
fountain Second { value: Int = 2 }
drink mut holder = First
holder = Second
drink snapshot = holder
drink factories = [First]
factories[0] = Second
drink direct: Second = new holder()
drink copied: Second = snapshot()
drink indexed: Second = factories[0]()
pour [direct.value, copied.value, indexed.value]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_OUTPUT + DENY),
        output="[2, 2, 2]\n",
    )


@pytest.mark.parametrize(
    "bindings",
    [
        "drink mut holder = First\nholder = Second\ndrink Snapshot = holder",
        "drink factories = [First]\nfactories[0] = Second\ndrink Snapshot = factories[0]",
    ],
)
def test_mutable_storage_does_not_supply_an_annotation_identity(bindings):
    text = (
        "fountain First {}\nfountain Second {}\n"
        + bindings
        + "\ndrink value: Snapshot = new First()\n"
    )
    program, parse_issues, _ = _parse_source(text)
    assert not parse_issues
    errors = Checker().check_all(program)
    assert any("unknown type name 'Snapshot'" in issue.format() for issue in errors)


def test_mutable_namespace_snapshots_do_not_supply_annotation_identity(tmp_path):
    for file in ("first.thirsty", "second.thirsty"):
        write(tmp_path / file, "fountain Cell {}\n")
    text = """import "first.thirsty" as first
import "second.thirsty" as second
drink mut chosen = first
drink erased: Any = second
chosen = erased
drink snapshot = chosen
drink Alias = snapshot.Cell
drink field: Alias = first.Cell()
"""
    entry = write(tmp_path / "entry.thirsty", text)
    program, parse_errors, _ = _parse_source(text)
    assert not parse_errors
    _, modules = compile_source_closure(entry, program, _parse_source)
    with pytest.raises(ValueError, match="unknown type name 'Alias'"):
        check_source_types(modules)

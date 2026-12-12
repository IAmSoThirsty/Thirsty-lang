"""Checked ordered-set annotations across the reference and governed Node hosts."""

from pathlib import Path

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.typesys import (
    AnyType,
    FloatType,
    IntType,
    ReservoirType,
    SetType,
    is_assignable,
    type_from_name,
)

from .test_function_effect_bounds import compile_program, run_both

IMPORT = 'import "thirst::collections" as c\n'


def test_ordered_set_contracts_are_covariant_only_in_read_positions():
    integers = SetType(IntType())
    numbers = SetType(FloatType())
    assert type_from_name("Set", require_known=True) == SetType(AnyType())
    assert type_from_name("Set[Int]", require_known=True) == integers
    assert is_assignable(integers, numbers, gradual=False)
    assert not is_assignable(numbers, integers, gradual=False)
    assert not is_assignable(ReservoirType(integers), ReservoirType(numbers))
    assert not is_assignable(integers, ReservoirType(IntType()))


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("type Set[T] = Reservoir[T]", "reserved type name"),
        ("type Bag[Set] = Reservoir[Set]", "reserved type parameter"),
        ("drink items: Set[Int, String]", "at most 1"),
        ("drink items: Set[Missing]", "unknown type name"),
        ("drink items: Set[Reservoir[Int]]", "immutable collection keys"),
        ("struct Row { id: Int }\ndrink items: Set[Row]", "immutable collection keys"),
        (
            "type Tags[T] = Set[Tuple[Int, T]]\ndrink bad: Tags[Dict]",
            "immutable collection keys",
        ),
        ("glass f(s: Set[Int]) { return s + s }", "equality and inequality"),
        ("glass f(s: Set[Int]) { return s < s }", "equality and inequality"),
        ("drink items: Set[Int] = [1]", "type mismatch"),
        ("glass f(s: Set[Int]) { drink b: Set[String] = s }", "type mismatch"),
        ("glass f(s: Set[Int]) { for n in s { drink b: Bool = n } }", "type mismatch"),
        ("glass f(s: Set[Int]) { return s[0] }", "indexing requires"),
        ("glass f(s: Set[Int]) { return s[:] }", "slicing requires"),
        ("glass f(s: Set[Int]) { s[0] = 1 }", "index"),
        (
            "glass f(s: Set[Int]) -> Reservoir[String] { return [v for v in s] }",
            "type mismatch",
        ),
        (
            "enum One { Read }\nenum Two { Read }\nglass f(s: Set[One]) { drink b: Set[Two] = s }",
            "type mismatch",
        ),
    ],
)
def test_set_type_diagnostics(source, message):
    _, errors, _ = _check_source(source)
    assert any(message in e.message.lower() for e in errors), errors


def test_documented_set_example_and_formatter(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    examples = guide.read_text(encoding="utf-8").split("```thirsty\n")[1:]
    (example,) = [
        text.split("```", 1)[0] for text in examples if "drink team: Set[Role]" in text
    ]
    ast, errors, _ = _check_source(example)
    assert not errors
    formatted = format_program(ast)
    parsed, errors, _ = _check_source(formatted)
    assert not errors and format_program(parsed) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, example),
        output="Role.Editor\nRole.Reader\nstaff\n",
    )


def test_dynamic_values_check_kind_and_members_at_all_boundaries(tmp_path):
    source = IMPORT + """type Group[T] = Set[T]
glass collect(s: Group[Int]) -> Reservoir[Int] { return [i for i in s] }
glass checked(s: Any) -> Set[Int] { return s }
drink good: Any = c.set([3, 1, 3])
drink bad: Any = c.set([1, false])
drink mut chosen: Group[Int] = good
spillage { chosen = bad } error { pour "assignment" }
spillage { collect(bad) } error { pour "argument" }
spillage { checked(bad) } error { pour "return" }
spillage { drink wrong: Set = c.tuple([3, 1]) } error { pour "kind" }
drink mixed: Set = bad
drink numeric: Set[Float] = chosen
pour [collect(chosen), numeric, mixed]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "assignment\nargument\nreturn\nkind\n"
            "[[3, 1], set([3, 1]), set([1, False])]\n"
        ),
    )


def test_nested_contracts_reject_alias_writes_without_publishing_changes(tmp_path):
    source = IMPORT + """drink raw: Any = {}
drink open_view: Dict[Set, Any] = raw
drink table: Dict[Set[Tuple[Int, String]], Reservoir[Set[Int]]] = raw
drink key = c.set([c.tuple([1, "a"])])
drink data: Any = [c.set([5, 6])]
raw[key] = data
drink rejected: Any = [c.set([7])]
spillage { open_view[c.set([c.tuple([true, "a"])])] = rejected } error { pour "key" }
push(rejected, false)
spillage { push(data, c.set([1, false])) } error { pour "item" }
spillage { raw[key] = [c.set(["bad"])] } error { pour "value" }
spillage { drink bad: Dict[Set[Tuple[Bool, String]], Any] = raw } error { pour "conflict" }
pour [table[key], rejected]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="key\nitem\nvalue\nconflict\n[[set([5, 6])], [set([7]), False]]\n",
    )


def test_same_numeric_member_keeps_the_type_of_the_first_representative(tmp_path):
    source = IMPORT + """drink yes: Set[Bool] = c.set([true, 1, 1.0])
drink one: Set[Int] = c.set([1, true, 1.0])
drink mixed: Any = c.set([yes, one])
drink valid: Set[Set[Bool]] = mixed
spillage { drink wrong: Set[Set[Int]] = mixed } error { pour "first" }
pour [yes == one, valid]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="first\n[True, set([set([True])])]\n",
    )


def test_payload_enum_fields_and_callable_contracts(tmp_path):
    source = IMPORT + """enum Item { Idle, Data(value: Int) }
enum Other { Idle, Data(value: Int) }
struct Row { members: Set[Item] }
glass keep(items: Set[Item]) -> Set[Item] { return items }
drink item = Item.Data(4)
drink row = new Row(c.set([Item.Idle, item]))
drink foreign: Any = c.set([Other.Idle])
drink callback: Callable[Set[Item], Set[Item]] = keep
spillage { row.members = foreign } error { pour "field" }
spillage { callback(foreign) } error { pour "call" }
pour callback(row.members)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="field\ncall\nset([Item.Idle, Item.Data])\n",
    )


def test_repeated_set_members_share_the_contract_visit_limit(tmp_path):
    # One visit to the reservoir plus eleven per set occurrence. 9,090
    # occurrences fit the 100,000-visit budget. One more exceeds it.
    source = IMPORT + """drink ten = c.set([0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
drink smaller: Any = [ten] * 9090
drink larger: Any = [ten] * 9091
drink checked: Reservoir[Set[Int]] = smaller
spillage { drink over: Reservoir[Set[Int]] = larger } error { pour "bounded" }
push(larger, false)
spillage { push(smaller, false) } error { pour "typed" }
pour [size(checked), size(larger)]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="bounded\ntyped\n[9090, 9092]\n",
    )


def test_set_contract_does_not_authorize_wire_conversion(tmp_path):
    source = IMPORT + """import "thirst::json" as j
drink members: Set[String] = c.set(["read"])
spillage { pour j.stringify(members) } error { pour "json" }
glass publish(items: Set[String]) requires true { pour "unreachable" }
spillage { publish(members) } error { pour "caught" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="json\n",
        error="governance denied",
    )

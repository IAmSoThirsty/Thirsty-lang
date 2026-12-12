"""Enum identity across governed hosts and collection key contracts."""

from dataclasses import replace
from enum import Enum
from pathlib import Path

import pytest

from utf.thirsty_lang import js_host
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.module_system import STDLIB_MODULES
from utf.thirsty_lang.typesys import DictType, IntType, StructType, TupleType

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_value_projection import parse
from .test_js_source_modules import write

IMPORT = 'import "thirst::collections" as c\n'


def test_documented_enum_key_program(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    examples = guide.read_text(encoding="utf-8").split("```thirsty\n")[1:]
    (example,) = [
        text.split("```", 1)[0]
        for text in examples
        if "drink work: Dict[State, Int]" in text
    ]
    run_both(
        tmp_path,
        *compile_program(tmp_path, example),
        output="1\n[State.Busy, State.Idle]\n",
    )


def test_plain_members_preserve_first_position_and_do_not_collide_with_text(tmp_path):
    source = IMPORT + """enum State { Idle, Busy }
drink alias = State("Idle")
drink mixed: Any = c.dict([[State.Idle, 2], ["State.Idle", 8], [State.Busy, 5]])
mixed[alias] = 6
pour mixed
drink grouped = c.group_by(glass(x) { return x }, [alias, State.Busy, State.Idle])
pour c.items(grouped)
drink left = c.set([alias, State.Busy, "State.Idle", State.Idle])
drink right = c.set([State.Busy, State.Idle])
pour c.set_intersection(left, right)
pour c.set_difference(left, right)
pour c.unique([c.tuple([left]), c.tuple([c.set_union(right, left)])])
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "{State.Idle: 6, 'State.Idle': 8, State.Busy: 5}\n"
            "[(State.Idle, [State.Idle, State.Idle]), (State.Busy, [State.Busy])]\n"
            "set([State.Idle, State.Busy])\nset(['State.Idle'])\n"
            "[(set([State.Idle, State.Busy, 'State.Idle']),)]\n"
        ),
    )


def test_payload_identity_survives_mutation_and_nested_key_lookups(tmp_path):
    source = IMPORT + """enum Reply { Empty, Data(items: Reservoir[Int]) }
drink shared: Any = [7]
drink first = Reply.Data(shared)
drink alias = first
drink second = Reply.Data(shared)
drink table: Dict[Reply, String] = {first: "one", second: "two", Reply.Empty: "nil"}
drink members = c.set([first, second, alias, Reply.Empty, Reply("Empty")])
drink nested: Any = {c.tuple([members]): 42}
shared[0] = 8
spillage { shared[0] = false } error { pour "typed" }
pour [first == second, table[alias], table[second], table[Reply("Empty")]]
pour nested[c.tuple([c.set([Reply.Empty, second, alias])])]
pour [size(members), size(c.unique([first, alias, second])), members]
spillage { table[Reply.Data(shared)] } error { pour "distinct" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "typed\n[False, 'one', 'two', 'nil']\n42\n"
            "[3, 2, set([Reply.Data, Reply.Data, Reply.Empty])]\ndistinct\n"
        ),
    )


def test_module_declarations_are_distinct_even_with_same_spelling(tmp_path):
    write(
        tmp_path / "neighbor.thirsty",
        "enum State { Idle, Busy }\n"
        "glass idle() -> State { return State.Idle }\n"
        "glass bind(data: Any) { drink view: Dict[State, Int] = data }\n",
    )
    source = IMPORT + """import "./neighbor.thirsty" as neighbor
enum State { Idle, Busy }
drink other: Any = neighbor.idle()
drink raw: Any = {}
drink typed: Dict[State, Int] = raw
spillage { neighbor.bind(raw) } error { pour "incompatible" }
raw[State.Idle] = 1
drink broad: Dict[Any, Any] = raw
spillage { broad[other] = 3 } error { pour "foreign" }
spillage { raw["State.Idle"] = 4 } error { pour "string" }
drink both: Any = {State.Idle: 5, other: 6}
pour [typed[State.Idle], both[State.Idle], both[neighbor.idle()]]
pour size(c.unique([State.Idle, other, neighbor.idle()]))
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="incompatible\nforeign\nstring\n[1, 5, 6]\n2\n",
    )


def test_tuple_keys_and_failed_bindings_through_aliases(tmp_path):
    source = IMPORT + """enum State { Idle, Busy }
enum Other { Idle, Busy }
drink raw: Any = {}
drink pairs: Dict[Tuple[State, Int], Reservoir[Int]] = raw
drink child: Any = [9]
spillage { raw[c.tuple([Other.Idle, 1])] = child } error { pour "foreign" }
push(child, false)
raw[c.tuple([State.Idle, 1])] = [7]
spillage { raw[c.tuple([State.Idle, 1])][0] = "bad" } error { pour "value" }
pour [pairs[c.tuple([State("Idle"), 1])], child]
drink wrong: Any = {Other.Idle: [1]}
spillage { drink bad: Dict[State, Reservoir[Int]] = wrong } error { pour "existing" }
push(wrong[Other.Idle], false)
pour wrong
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="foreign\nvalue\n[[7], [9, False]]\nexisting\n{Other.Idle: [1, False]}\n",
    )


def test_duplicates_precede_value_effects_and_failed_construction_is_atomic(tmp_path):
    source = """enum State { Idle, Busy }
glass note() -> Int { pour "value"; return 2 }
drink mut data: Any = {State.Busy: 3}
spillage { data = {key: note() for key in [State.Idle, State("Idle")]} }
error { pour "duplicate" }
pour data
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="value\nduplicate\n{State.Busy: 3}\n",
    )


@pytest.mark.parametrize("key", ["State.Idle", "Reply.Data(7)"])
def test_wire_boundaries_reject_enum_keys_without_coercion(tmp_path, key):
    source = (
        """import "thirst::json" as j
enum State { Idle }
enum Reply { Data(count: Int) }
drink raw: Any = {}
"""
        + f'raw[{key}] = "private"\n'
        + """spillage { pour j.stringify([raw]) } error { pour "json" }
glass send(data) requires true { pour "unreachable" }
spillage { send(raw) } error { pour "caught" }
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="json\n",
        error="governance denied",
    )


def test_non_enum_nominals_cannot_enter_the_key_contract_or_collections(tmp_path):
    identity = object()
    row = StructType("Row", declaration_id=identity)
    for key in (row, TupleType(row)):
        with pytest.raises(ValueError, match="does not support annotation"):
            js_host.collection_contract(
                "Dict[Row, Int]",
                checked_type=DictType(key, IntType()),
                nominal_tags={id(identity): "row"},
            )
    source = IMPORT + """struct Row { value: Int }
drink obj: Any = new Row(1)
spillage { c.unique([obj]) } error { pour "struct" }
spillage { c.set([{"kind": "enum", "variant": "Idle"}]) } error { pour "map" }
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="struct\nmap\n")


def test_reference_rejects_foreign_and_borrowed_registrations_before_hashing():
    class Foreign(Enum):
        Idle = "Idle"

        def __hash__(self):
            raise AssertionError("foreign hash invoked")

    interpreter = Interpreter()
    try:
        first, other, item, foreign = interpreter.interpret(
            parse(
                "enum State { Idle }\nenum Other { Idle }\n"
                "enum Reply { Data(value: Int) }\nenum Response { Data(value: Int) }\n"
                "[State.Idle, Other.Idle, Reply.Data(1), Response.Data(1)]"
            )
        )
        unique = STDLIB_MODULES["thirst::collections"]()["unique"]
        assert unique([first, other, first, item, item]) == [first, other, item]
        type(other)._thirsty_native_identity = type(first)._thirsty_native_identity
        for invalid in (
            Foreign.Idle,
            other,
            replace(item, native_identity=foreign.native_identity),
            replace(item, variant="Missing"),
            replace(item, items=()),
        ):
            with pytest.raises(TypeError, match="immutable guest values"):
                unique([(invalid,)])
    finally:
        interpreter.executor.shutdown(wait=True)

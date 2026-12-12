"""Builtin get and pop obey the ordinary hosts' indexing and mutation contracts."""

import json
from pathlib import Path

import pytest

from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.invocation_instructions import CallInstruction
from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.sequences import MAX_COLLECTION_KEY_DEPTH
from utf.thirsty_lang.typesys import IntType, StringType, ValueChoiceType, VoidType

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write


def test_documented_access_and_removal(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Reading and removing items\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    formatted = format_program(parse(example))
    assert format_program(parse(formatted)) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted),
        output="17\né\n3\n9\n[4]\n4\nNone\n",
    )


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("pour get([1], true)", "E901"),
        ("pour get([1], 0.5)", "E901"),
        ('pour get("abc", "0")', "E901"),
        ("pour get(5, 0)", "E901"),
        ("pour pop(1)", "E901"),
        ("pour pop([], 0)", "E030"),
        ("pour get([])", "E030"),
        ("pour get([], index: 0)", "E901"),
        ("drink s: String = get([1], 0)", "E021"),
        ('drink n: Int = get([1, "word"], 1)', "E021"),
        ("drink n: Int = pop([1])", "E021"),
        ('drink r: Dict[String, Int] = {"key": 2}\npour get(r, 1)', "E021"),
    ],
)
def test_static_access_contract(text, code):
    assert code in [error.code for error in check(text)]


def test_argument_spans_and_checked_results():
    errors = check("pour get([1], true)")
    assert [(e.code, e.span) for e in errors] == [("E901", (1, 15, 1, 19))]
    assert [e.code for e in check("pour get(missing, absent)")] == ["E011", "E011"]
    mod = check_module_ir(parse('drink a = get("a", 0)\ndrink b = pop([1])\n'))
    read, take = (
        mod.invocation_instruction(stmt.init_expr, CallInstruction)
        for stmt in mod.program.stmts
    )
    assert isinstance(read.result_type, StringType)
    assert isinstance(take.result_type, ValueChoiceType)
    assert {type(t) for t in take.result_type.alternatives} == {IntType, VoidType}


def test_aliases_removal_and_lookup_order(tmp_path):
    text = """import "thirst::collections" as c
import "thirst::range" as ranges
import "thirst::reservoir" as r
drink items: Any = [2, 8]
drink typed: Reservoir[Int] = items
drink take = pop
drink fetch = get
glass read_items() { pour "receiver"; return items }
glass position() { pour "index"; return -1 }
pour get(read_items(), position())
pour [fetch(typed, -1), r.get(typed, -1), take(items), typed[0]]
spillage { push(items, "blocked") } error { pour "contract" }
pour [pop(typed), take(items), push(items, 7), fetch(typed, 0)]
drink key = c.tuple([1, 2])
drink table: Any = {}
table[key] = 17
pour get(table, c.tuple([1, 2]))
pour [get(c.bytes([0, 255]), -1), get(key, 0), fetch("ab🌐c", -2)]
drink series = ranges.between(0, 1000000000000000000000000000000000000000000000000000000000001)
pour [get(series, -1), fetch(series[::-1], -1)]
glass identity(x) { return x }
glass custom(get, pop) { return get(pop("local")) }
pour custom(identity, identity)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output=(
            "receiver\nindex\n8\n[8, None, 8, 2]\ncontract\n[2, None, 1, 7]\n17\n"
            "[255, 1, '🌐']\n[" + str(10**60) + ", 0]\n" + "local\n"
        ),
    )


def test_dynamic_errors_match_brackets_and_leave_reservoir_unchanged(tmp_path):
    text = """import "thirst::range" as ranges
drink typed: Reservoir[Int] = [7]
drink series = ranges.between(2, 8)
drink table = {"name": 5}
drink results: Reservoir[String] = []
glass check_invalid(value, index) {
    spillage { get(value, index) } error { push(results, "get") }
    spillage { value[index] } error { push(results, "index") }
}
check_invalid(typed, true)
check_invalid("xyz", 1.0)
check_invalid(series, false)
check_invalid(table, "absent")
check_invalid([3], 1000000000000000000000000000000)
drink take = pop
spillage { take("abc") } error { push(results, "type") }
spillage { take(typed, 0) } error { push(results, "arity") }
pour results
pour typed
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output=str(["get", "index"] * 5 + ["type", "arity"]) + "\n[7]\n",
    )


def test_source_export_preserves_authority_and_denial_order(tmp_path):
    write(tmp_path / "library.thirsty", 'glass announce() { pour "allowed" }\n')
    text = """import "library.thirsty" as library
drink emit = get(library, "announce")
emit()
library["announce"]()
"""
    run_both(tmp_path, *compile_program(tmp_path, text), output="allowed\nallowed\n")
    denied = tmp_path / "deny"
    denied.mkdir()
    write(denied / "library.thirsty", 'glass announce() { pour "hidden" }\n')
    run_both(
        denied,
        *compile_program(
            denied, text, 'when action == "import" => ALLOW\nwhen true => DENY\n'
        ),
        output="",
        code=2,
        error="governance denied",
    )


def test_no_index_coercion_and_no_unchecked_tuple_hashing():
    class Foreign:
        def __index__(self):
            raise AssertionError("coercion was attempted")

        def __getitem__(self, index):
            raise AssertionError("foreign lookup was attempted")

    for obj, index in (([1], Foreign()), (Foreign(), 0), ("abc", False)):
        with pytest.raises(TypeError):
            BUILTINS["get"](obj, index)
    key = 1
    for _ in range(MAX_COLLECTION_KEY_DEPTH + 1):
        key = (key,)
    with pytest.raises(ValueError, match="traversal limit"):
        BUILTINS["get"]({}, key)


def test_unicode_index_differential_and_exact_step_counts(tmp_path):
    cases = []
    for text in (
        "",
        "🌊",
        "A🌊B",
        "e\u0301",
        "😎🌊𐐷Z🐟",
        "a" * 255 + "🌊𐐷",
        "🌊" * 257,
    ):
        size = len(text)
        for index in [*range(-size - 1, size + 1), 10**100, -(10**100)]:
            distance = index + 1 if index >= 0 else -index
            cost = (min(distance, size) + 255) // 256
            if -size <= index < size:
                value = text[index]
                assert BUILTINS["get"](text, index) == value
            else:
                with pytest.raises(IndexError):
                    BUILTINS["get"](text, index)
                value = None
            cases.append([text, str(index), value, cost])
    run_node_probe(
        tmp_path,
        "const cases = " + json.dumps(cases, ensure_ascii=False) + ";\n" + r"""
const assert = require('node:assert/strict');
for (const [text, digit, result, cost] of cases) {
  const index = BigInt(digit);
  for (const read of [() => __get(text, index, 'probe'), () => __builtinGet(text, index)]) {
    const before = __steps;
    if (result === null) assert.throws(read, RangeError);
    else assert.equal(read(), result);
    assert.equal(__steps - before, BigInt(cost));
  }
}
for (const size of [0, 1, 256, 257, 512]) {
  const before = __steps;
  assert.equal(__length("🌊".repeat(size)), BigInt(size));
  assert.equal(__steps - before, BigInt(Math.ceil(size / 256)));
}
""",
    )


def test_reference_scan_budget_includes_the_character_at_each_end():
    domain = ExecutionDomain(ExecutionLimits(max_steps=1))
    text = "🌊" * 257
    try:
        for index in (0, -1, 255, -256):
            with domain.enter():
                assert BUILTINS["get"](text, index) == "🌊"
        for name, args in [
            ("get", (text, 256)),
            ("get", (text, -257)),
            ("get", (text, 10**100)),
            ("length", (text,)),
            ("size", (text,)),
        ]:
            with (
                pytest.raises(ExecutionStopped, match="step limit exceeded"),
                domain.enter(),
            ):
                BUILTINS[name](*args)
    finally:
        domain.close()


@pytest.mark.parametrize(
    "expression", ["get(text, -60000)", "text[59999]", "size(text)"]
)
def test_budget_stop_cannot_be_caught(tmp_path, expression):
    text = f'drink text = "a" * 60000\nspillage {{ pour {expression} }} error {{ pour "caught" }}\n'
    source, artifact, policy = compile_program(tmp_path, text)
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            100,
            code=1,
            output="",
            error="step limit exceeded",
        )

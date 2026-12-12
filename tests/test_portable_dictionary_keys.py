"""Immutable dictionary keys, typed aliases and the string-only wire boundary."""

from pathlib import Path

import pytest

from utf.thirsty_lang import js_host
from utf.thirsty_lang.module_system import check_native_dictionary_key

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe

IMPORT = 'import "thirst::collections" as c\n'


def test_documented_typed_dictionary_program(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    examples = guide.read_text(encoding="utf-8").split("```thirsty\n")[1:]
    (example,) = [
        text.split("```", 1)[0]
        for text in examples
        if "drink scores: Dict[Int, String]" in text
    ]
    run_both(tmp_path, *compile_program(tmp_path, example), output="ready\n3\n")


def test_numeric_keys_keep_original_representatives_through_replacement(tmp_path):
    source = (
        IMPORT + """drink data: Dict[Any, Any] = {true: "old", "1": 2, -0.0: 3, none: 4}
data[1.0] = "new"
data[false] = 5
drink seen: Any = []
for key in data { push(seen, c.kind(key)) }
pour [data, seen, data[1], data[0], data[none]]
drink grouped = c.group_by(glass(x) { return x }, [1, true, 1.0, "1", 0, false])
pour c.items(grouped)
evaporate data
data[1] = "fresh"
pour data
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "[{True: 'new', '1': 2, -0.0: 5, None: 4}, "
            "['bool', 'string', 'float', 'none'], 'new', 5, 4]\n"
            "[(1, [1, True, 1.0]), ('1', ['1']), (0, [0, False])]\n{1: 'fresh'}\n"
        ),
    )


def test_structural_keys_in_builders_combinations_and_grouping(tmp_path):
    source = IMPORT + """drink a = c.tuple([true, c.set(["x", 2])])
drink b = c.tuple([1.0, c.set([2.0, "x"])])
drink bin = c.bytes([65])
drink mapping: Any = c.dict([[a, 1], [bin, 2], ["bytes:QQ==", 3]])
drink copy = c.with_item(mapping, b, 9)
drink overlay = {b: 8, c.encode_utf8("A"): 7}
drink combined = mapping ^ overlay
drink groups = c.group_by(glass(row) { return row }, [a, b])
pour [mapping[b], copy[a], combined[a], combined[bin], combined["bytes:QQ=="]]
pour [c.has(mapping, b), combined == c.merge(mapping, overlay, true), mapping == copy]
pour [c.kind(c.keys(copy)[0][0]), size(groups[b]), c.keys(combined) == c.keys(mapping)]
spillage { c.merge(mapping, overlay) } error { pour "duplicate" }
spillage { c.dict([[a, 1], [b, 2]]) } error { pour "pairs" }
spillage { mapping[c.tuple([[1]])] = 1 } error { pour "mutable" }
pour size(mapping)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "[1, 9, 8, 7, 3]\n[True, True, False]\n['bool', 2, True]\n"
            "duplicate\npairs\nmutable\n3\n"
        ),
    )


def test_checked_keys_and_values_bind_atomically_through_aliases(tmp_path):
    source = IMPORT + """drink raw: Any = {1: [7]}
drink data: Dict[Int, Reservoir[Int]] = raw
drink other: Any = ["ok"]
spillage { raw[true] = other } error { pour "wrong key" }
spillage { raw[1] = other } error { pour "wrong value" }
push(other, false)
spillage { drink bad: Dict[Bool, Any] = raw } error { pour "incompatible" }
drink alias: Dict[Any, Any] = raw
spillage { alias[false] = [8] } error { pour "still typed" }
drink child: Any = [9]
raw[3] = child
spillage { push(child, false) } error { pour "child" }
pour [data[1], data[3], other, c.keys(raw)]
drink unbound: Any = {1: [1], "x": [2]}
spillage { drink invalid: Dict[Int, Reservoir[Int]] = unbound } error { pour "existing" }
push(unbound[1], false)
pour unbound[1]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "wrong key\nwrong value\nincompatible\nstill typed\nchild\n"
            "[[7], [9], ['ok', False], [1, 3]]\nexisting\n[1, False]\n"
        ),
    )


def test_tuple_and_byte_key_annotations_are_enforced_on_writes(tmp_path):
    source = IMPORT + """drink raw: Any = {}
drink pairs: Dict[Tuple[Int, String], Int] = raw
raw[c.tuple([1, "a"])] = 4
spillage { raw[c.tuple([1, 2])] = 5 } error { pour "element" }
spillage { raw[c.tuple([1])] = 5 } error { pour "arity" }
drink blob: Any = {}
drink binary: Dict[Bytes, Int] = blob
blob[c.encode_utf8("A")] = 11
spillage { blob["A"] = 3 } error { pour "bytes" }
pour [pairs[c.tuple([1, "a"])], binary[c.bytes([65])]]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="element\narity\nbytes\n[4, 11]\n",
    )


def test_comprehensions_detect_duplicate_before_value_effects(tmp_path):
    source = """glass note(n: Int) -> Int { pour n; return n }
drink keep: Dict[Int, Int] = {i: i * i for i in [1, 2]}
drink mut result_table: Any = keep
spillage { result_table = {key: note(7) for key in [true, 1.0]} }
error { pour "collision" }
pour result_table
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="7\ncollision\n{1: 1, 2: 4}\n",
    )


def test_json_and_policy_refuse_non_string_keys_without_coercion(tmp_path):
    source = """import "thirst::json" as j
drink raw: Any = j.parse("{}")
raw[1] = "private"
spillage { j.get(raw, 1) } error { pour "get" }
spillage { j.set(raw, 2, "extra") } error { pour "set" }
spillage { pour j.stringify([raw]) } error { pour "encode" }
pour size(raw)
glass send(data) requires true { pour "unreachable" }
spillage { send(raw) } error { pour "caught" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="get\nset\nencode\n1\n",
        error="governance denied",
    )


def test_unbound_quenched_dictionary_and_attached_field_contract(tmp_path):
    source = IMPORT + """drink loose: Any = quenched(5)
loose[1] = "record"
drink view: Dict[Any, Any] = loose
view[c.tuple([2])] = 7
pour [loose[true], loose[c.tuple([2.0])], loose["value"]]
drink alias: Any = quenched(6)
drink typed: Quenched[Int] = alias
spillage { alias[1] = 7 } error { pour "extra" }
spillage { alias["value"] = "bad" } error { pour "type" }
pour (condense typed)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="['record', 7, 5]\nextra\ntype\n6\n",
    )


def test_rejected_keys_precede_value_effects_and_cannot_mutate(tmp_path):
    source = IMPORT + """drink mut key: Any = 0
times 18 { key = c.tuple([key, key]) }
glass publish() { pour "unexpected"; return 1 }
drink mut table: Any = {"keep": 1}
spillage { table = {key: publish()} } error { pour "literal" }
spillage { table[key] = 2 } error { pour "write" }
spillage { pour table[key] } error { pour "read" }
pour table
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="literal\nwrite\nread\n{'keep': 1}\n",
    )


def test_repeated_native_key_branches_are_bounded():
    shared = 0
    for _ in range(40):
        shared = (shared, shared)
    with pytest.raises(ValueError, match="traversal limit"):
        check_native_dictionary_key(shared)
    assert js_host.collection_contract("Dict[Int, String]") == ("Dict", "String", "Int")


def test_index_misses_and_rejected_writes_do_not_change_key_identity(tmp_path):
    run_node_probe(
        tmp_path,
        """
const assert = require('node:assert/strict');
const d = __dict([], 'create');
const tuple = __collections().get('tuple');
const key = tuple([3n, 'record']);
const equivalent = tuple([3.0, 'record']);
assert.throws(() => __get(d, key, 'read'), /dictionary key not found/);
assert.throws(() => __set(1n, d, tuple([key, []]), 'write'), /immutable/);
assert.throws(() => __set(1n, d, Infinity, 'write'), /finite/);
assert.equal(d.size, 0);
__set(11n, d, equivalent, 'write');
assert.equal(__get(d, key, 'read'), 11n);
assert.equal([...d.keys()][0], equivalent);
assert.equal(d.delete(key), true);
d.set(key, 12n);
d.forEach((v, k) => { assert.equal(k, key); assert.equal(v, 12n); });
let shared = 0n;
for (let i = 0; i < 40; ++i) shared = tuple([shared, shared]);
assert.throws(() => d.has(shared), /traversal limit/);
assert.equal(d.size, 1);
for (let i = 1; i < __dictionaryEntryLimit; i++) d.set(String(i), 0n);
__set(17n, d, equivalent, 'at capacity');
assert.equal(d.get(key), 17n);
assert.throws(() => __set(1n, d, 3n, 'full'), /Dictionary entry limit exceeded/);
assert.equal(d.size, __dictionaryEntryLimit);
""",
    )

"""Structural set lookups and original representative parity on both hosts."""

from pathlib import Path

import pytest

from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe

IMPORT = 'import "thirst::collections" as c\n'


def test_documented_permission_membership(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    examples = guide.read_text(encoding="utf-8").split("```thirsty\n")[1:]
    (example,) = [
        text.split("```", 1)[0]
        for text in examples
        if "drink rights: Set[Permission]" in text
    ]
    run_both(
        tmp_path, *compile_program(tmp_path, example), output="True\nFalse\nFalse\n"
    )


def test_signed_zero_survives_iteration_equality_and_algebra(tmp_path):
    source = IMPORT + """drink left: Set[Float] = c.set([-0.0, 0, 0.0, 4])
drink right = c.set([false, 5, 4])
drink rows: Any = []
for v in left { push(rows, v) }
pour [left, c.to_list(left), rows, size(left)]
pour [c.has(left, false), c.has(left, 0), c.has(left, 0.0), c.has(left, -0.0)]
pour [c.set_union(left, right), c.set_intersection(left, right), c.set_difference(left, c.set([4]))]
pour [c.set_union(right, left), left == c.set([4.0, false]), c.set([0.0, -0.0])]
pour [c.has(c.set([left]), c.set([4, 0])), c.has(c.set(), none)]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "[set([-0.0, 4]), [-0.0, 4], [-0.0, 4], 2]\n"
            "[True, True, True, True]\n"
            "[set([-0.0, 4, 5]), set([-0.0, 4]), set([-0.0])]\n"
            "[set([False, 5, 4]), True, set([0.0])]\n[True, False]\n"
        ),
    )


def test_nested_structural_membership_is_distinct_from_display(tmp_path):
    source = IMPORT + """enum Event { Data(n: Int) }
drink event = Event.Data(7)
drink member = c.tuple([event, c.set([true, "x"]), c.bytes([65])])
drink same = c.tuple([event, c.set(["x", 1.0]), c.encode_utf8("A")])
drink separate = c.tuple([Event.Data(7), c.set([1, "x"]), c.bytes([65])])
drink bag = c.set([member, "bytes:QQ==", none])
drink copy = c.set_intersection(bag, c.set([same, separate]))
drink lookup: Dict[Any, Int] = {member: 1, "name": 2}
pour [c.has(bag, same), c.has(bag, separate), c.has(bag, none), c.has(bag, c.bytes([65]))]
pour [c.has(copy, same), c.has(copy, separate), c.has(lookup, same), c.has(lookup, "name")]
pour [c.has(c.set_difference(bag, copy), member), c.has(c.set_union(copy, bag), none)]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            "[True, False, True, False]\n[True, False, True, True]\n[False, True]\n"
        ),
    )


def test_invalid_probes_are_rejected_even_for_empty_sets(tmp_path):
    source = IMPORT + """drink items = c.set([1, 2])
spillage { c.has(items, c.tuple([[1]])) } error { pour "nested" }
spillage { c.has(c.set(), {}) } error { pour "empty" }
spillage { c.has([1], 1) } error { pour "list" }
spillage { c.has(c.tuple([1]), 1) } error { pour "tuple" }
pour [items, c.has(items, 2), c.has(items, 3)]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="nested\nempty\nlist\ntuple\n[set([1, 2]), True, False]\n",
    )


def test_namespace_probes_validate_before_reporting_a_miss(tmp_path):
    source = IMPORT + """drink mut key: Any = 0
times 65 { key = c.tuple([key]) }
spillage { pour c.has(c, []) } error { pour "mutable" }
spillage { pour c.has(c, key) } error { pour "deep" }
pour [c.has(c, "has"), c.has(c, "missing"), c.has(c, c.tuple([0]))]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="mutable\ndeep\n[True, False, False]\n",
    )


def test_reference_namespace_refuses_nonfinite_probes():
    c = STDLIB_MODULES["thirst::collections"]()
    with pytest.raises(ValueError, match="finite"):
        c["has"](c, float("inf"))


def test_node_repeated_probes_are_bounded_and_do_not_mutate_the_set(tmp_path):
    run_node_probe(
        tmp_path,
        """
const assert = require('node:assert/strict');
const c = __collections(), tuple = c.get('tuple'), set = c.get('set'), has = c.get('has');
const items = set(Array.from({length: 2048}, (_, i) => tuple([BigInt(i)])));
const before = __steps;
for (let i = 0; i < 4096; ++i) assert.equal(has(items, tuple([i])), i < 2048);
assert.ok(__steps - before <= 8192n);
assert.equal(items.size, 2048);
assert.ok(has(items, tuple([0n])));
let nested = 0n;
for (let i = 0; i < 65; ++i) nested = tuple([nested]);
assert.throws(() => has(items, nested), /traversal limit/);
assert.throws(() => has(items, Infinity), /finite/);
assert.throws(() => has(c, Infinity), /finite/);
assert.equal(items.size, 2048);
""",
    )

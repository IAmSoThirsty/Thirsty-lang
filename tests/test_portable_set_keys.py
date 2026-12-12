"""Structural set membership on the reference and governed Node hosts."""

import pytest

from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch

IMPORT = 'import "thirst::collections" as c\n'


def test_structural_members_preserve_order_and_first_representation(tmp_path):
    program = IMPORT + """drink first = c.tuple([true, c.bytes([65]), c.set([2, "x"])])
drink same = c.tuple([1.0, c.encode_utf8("A"), c.set(["x", 2.0])])
drink different = c.tuple([1, c.bytes([65]), c.set(["x", 3])])
drink left = c.set([first, same, c.bytes([65]), c.tuple([65])])
drink right = c.set([different, same, c.bytes([65])])
pour left
pour c.set_intersection(left, right)
pour c.set_difference(left, right)
pour c.to_list(c.set_union(left, right)) == [first, c.bytes([65]), c.tuple([65]), different]
pour left == c.set([c.tuple([65]), c.bytes([65]), same])
pour left == right
pour c.unique([c.set([first, different]), c.set([different, same])]) == [c.set([first, different])]
pour size(c.unique([c.bytes(), c.tuple(), c.set(), "tuple:", "set:", "bytes:", "bytes:QQ==", c.bytes([65])]))
pour size(c.set([c.tuple([none, false]), c.tuple([none, 0]), c.tuple([0, none])]))
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output=(
            "set([(True, b'A', set([2, 'x'])), b'A', (65,)])\n"
            "set([(True, b'A', set([2, 'x'])), b'A'])\n"
            "set([(65,)])\nTrue\nTrue\nFalse\nTrue\n8\n2\n"
        ),
    )


def test_nested_display_and_invalid_members_are_recoverable(tmp_path):
    program = IMPORT + r"""drink child: Any = ["plain", "it's", "x\ny"]
drink row = c.tuple([child])
pour {"words": child}
spillage { c.unique([row]) } error { pour "list" }
spillage { c.set([c.tuple([{}])]) } error { pour "map" }
push(child, "still mutable")
pour row
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output=(
            "{'words': ['plain', \"it's\", 'x\\ny']}\nlist\nmap\n"
            "(['plain', \"it's\", 'x\\ny', 'still mutable'],)\n"
        ),
    )


def test_structural_set_output_still_requires_authority(tmp_path):
    policy = (
        'when action == "import" and target == "thirst::collections" => ALLOW\n'
        "when true => DENY\n"
    )
    program = IMPORT + 'pour c.set([c.tuple(["private"])])\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, policy),
        code=2,
        output="",
        error="governance denied",
    )


@pytest.mark.parametrize(
    ("item", "copies", "budget"),
    [("c.tuple([1] * 70)", 6, 220), ("c.bytes([1] * 1024)", 800, 2000)],
)
def test_shared_children_cannot_avoid_execution_budget(tmp_path, item, copies, budget):
    program = IMPORT + (
        f'drink row = {item}\npour "ready"\n'
        f'spillage {{ pour c.set([row] * {copies}) }} error {{ pour "caught" }}\n'
    )
    source, artifact, policy = compile_program(tmp_path, program)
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
            str(budget),
            code=1,
            output="ready\n",
            error="step limit exceeded",
        )


def test_reference_key_limits_count_aliases_before_hashing():
    lib = STDLIB_MODULES["thirst::collections"]()
    nested = 1
    for _ in range(64):
        nested = (nested,)
    assert lib["unique"]([nested, nested]) == [nested]
    with pytest.raises(ValueError, match="traversal limit"):
        lib["set"]([(nested,)])
    wide = (0,) * 99_999
    assert lib["unique"]([wide]) == [wide]
    with pytest.raises(ValueError, match="traversal limit"):
        lib["dict"]([((wide, wide), 1)])
    shared = 0
    for _ in range(40):
        shared = (shared, shared)
    with pytest.raises(ValueError, match="traversal limit"):
        lib["unique"]([shared])
    with pytest.raises(ValueError, match="finite"):
        lib["set"]([(float("inf"),)])


def test_node_key_limits_count_aliases_before_publication(tmp_path):
    run_node_probe(
        tmp_path,
        """
const assert = require('node:assert/strict');
const lib = __collections(), tuple = lib.get('tuple'), unique = lib.get('unique');
let nested = 1n;
for (let i = 0; i < 64; i++) nested = tuple([nested]);
assert.deepEqual(unique([nested, nested]), [nested]);
assert.throws(() => lib.get('set')([tuple([nested])]), /traversal limit/);
const wide = tuple(Array(99999).fill(0n));
assert.deepEqual(unique([wide]), [wide]);
assert.throws(() => unique([tuple([wide, wide])]), /traversal limit/);
let shared = 0n;
for (let i = 0; i < 40; i++) shared = tuple([shared, shared]);
assert.throws(() => unique([shared]), /traversal limit/);
assert.throws(() => unique([tuple([Infinity])]), /finite/);
""",
    )

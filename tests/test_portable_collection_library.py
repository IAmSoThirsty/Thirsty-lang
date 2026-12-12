"""Exercise the portable collection library through both governed hosts."""

import pytest

from .test_function_effect_bounds import compile_program, run_both

IMPORT = 'import "thirst::collections" as c\n'


def test_dictionary_copies_preserve_order_and_nested_contracts(tmp_path):
    program = IMPORT + """drink row: Reservoir[Int] = [7]
drink base = {"b": row, "a": [2]}
drink copy = c.with_item(base, "a", [3])
drink merged = c.merge(copy, {"b": row, "c": [4]}, true)
drink pairs = c.items(merged)
push(pairs[0][1], 8)
drink results: Any = [c.kind(pairs[0]), pairs[0][0], c.values(base), c.values(copy)]
push(results, c.keys(merged))
push(results, c.values(c.dict(pairs)))
spillage { push(pairs[0][1], false) } error { push(results, "contract") }
spillage { pairs[0][1] = [9] } error { push(results, "immutable") }
spillage { c.merge(base, copy) } error { push(results, "duplicate") }
spillage { c.merge(base, copy, 1) } error { push(results, "flag") }
spillage { c.items([1]) } error { push(results, "input") }
push(results, c.keys(c.with_item(base, "new", 0)))
push(results, c.keys(base))
pour results == [
    "tuple", "b", [[7, 8], [2]], [[7, 8], [3]], ["b", "a", "c"],
    [[7, 8], [3], [4]], "contract", "immutable", "duplicate", "flag",
    "input", ["b", "a", "new"], ["b", "a"]
]
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="True\n")


def test_ordered_set_operations_keep_first_representatives(tmp_path):
    program = IMPORT + """drink left = c.set([3, true, 1, 2, 1.0, 3])
drink right = c.set([1.0, 4, 3, false])
drink union = c.to_list(c.set_union(left, right))
drink shared = c.to_list(c.set_intersection(left, right))
drink only = c.to_list(c.set_difference(left, right))
drink distinct = c.unique(c.tuple([1.0, true, 2, 1, 2]))
pour [union, shared, only, distinct]
pour c.kind(shared[1])
pour c.kind(distinct[0])
pour c.to_list(c.set_union(c.set(), left))
spillage { c.set_difference(left, [1]) } error { pour "operand" }
spillage { c.unique([[1]]) } error { pour "mutable" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output=(
            "[[3, True, 2, 4, False], [3, True], [2], [1.0, 2]]\n"
            "bool\nfloat\n[3, True, 2]\noperand\nmutable\n"
        ),
    )


def test_filter_and_reduce_handle_empty_input_and_explicit_none(tmp_path):
    program = IMPORT + """glass keep(item) { return item }
glass subtract(a, b) { return a - b }
glass fail(a, b) { throw "unexpected callback" }
glass replace(a, b) { return b }
drink values = c.filter(keep, [[], [2], {}, c.set(), c.bytes(), c.tuple([4])])
drink folded = c.reduce(subtract, c.tuple([9, 2, 1]))
drink seeded = c.reduce(subtract, c.bytes([2, 1]), 9)
drink results: Any = [size(values), values[0][0], values[1][0], folded, seeded]
push(results, c.reduce(fail, c.set([12])))
push(results, c.reduce(fail, [], none))
push(results, c.reduce(replace, [3], none))
spillage { c.reduce(fail, []) } error { push(results, 4) }
spillage { c.filter(12, []) } error { push(results, 5) }
spillage { c.reduce(12, [], 0) } error { push(results, 6) }
pour results
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="[2, 2, 4, 6, 6, 12, None, 3, 4, 5, 6]\n",
    )


@pytest.mark.parametrize(
    "expression", ["c.filter(send, [1])", "c.reduce(send, [1], 0)"]
)
def test_collection_callback_cannot_widen_caller_effects(tmp_path, expression):
    program = (
        IMPORT + f"""glass send(value, extra = 0) {{ pour "blocked"; return true }}
glass locked() effects [] {{ return {expression} }}
spillage {{ locked() }} error {{ pour "caught" }}
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        error="declared bound",
        output="",
    )

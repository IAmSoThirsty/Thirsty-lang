"""Exercise the portable collection library through both governed hosts."""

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

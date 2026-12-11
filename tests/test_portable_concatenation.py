"""Exact portable allocation limits for native sequence concatenation."""

import pytest

from utf.thirsty_lang.sequences import MAX_SEQUENCE_RESULT_UNITS

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_concatenation_preserves_order_and_shallow_identity(tmp_path):
    source = """import "thirst::collections" as c
drink original = [1]
drink joined = [original] + [[2]]
drink pair = c.tuple([original]) + c.tuple([[3]])
joined[0][0] = 7
pour original[0]
pour joined[1][0]
pour pair[0][0]
pour pair[1][0]
pour "ab" + "cd"
pour [3] ^ [4]
pour 6 + 7
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="7\n2\n7\n3\nabcd\n[3, 4]\n13\n",
    )


@pytest.mark.parametrize(
    ("segment", "extra", "operator", "segment_units"),
    [
        ('"\U0001f4a7" * {count}', '"x"', "+", 2),
        ("[42] * {count}", "[42]", "+", 1),
        ("c.tuple([42] * {count})", "c.tuple([42])", "+", 1),
        ("c.bytes([42] * {count})", "c.bytes([42])", "+", 1),
        ("[42] * {count}", "[42]", "^", 1),
    ],
    ids=("utf16", "reservoir", "tuple", "bytes", "combine"),
)
def test_concatenation_budget_exact_boundary_and_one_over(
    tmp_path, segment, extra, operator, segment_units
):
    count = MAX_SEQUENCE_RESULT_UNITS // (2 * segment_units)
    imports = 'import "thirst::collections" as c\n' if "c." in segment else ""
    source = (
        imports
        + f"""drink half = {segment.format(count=count)}
drink joined = half {operator} half
pour length(joined)
spillage {{ joined {operator} {extra}; pour "unexpected" }}
error (failure) {{ pour failure }}
pour length(joined)
"""
    )
    source_file, artifact, policy = compile_program(tmp_path, source)
    size = 2 * count
    expected = f"{size}\nSequence concatenation resource limit exceeded\n{size}\n"
    for host, entry in (("run", source_file), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "concat-test",
            "--max-steps",
            "8000000",
            output=expected,
        )


def test_combine_checks_limit_before_per_element_work(tmp_path):
    count = MAX_SEQUENCE_RESULT_UNITS // 2
    source = f"""drink left = [1] * {count + 1}
drink right = [2] * {count}
spillage {{ left ^ right; pour "unexpected" }}
error (failure) {{ pour failure }}
"""
    source_file, artifact, policy = compile_program(tmp_path, source)
    for host, entry in (("run", source_file), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "concat-test",
            "--max-steps",
            "200",
            output="Sequence concatenation resource limit exceeded\n",
        )

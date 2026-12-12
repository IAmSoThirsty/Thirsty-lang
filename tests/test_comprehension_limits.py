"""Host limits admit comprehension projections only while capacity remains."""

import pytest

from utf.thirsty_lang.execution import ExecutionDomain, ExecutionLimits
from utf.thirsty_lang.sequences import MAX_SEQUENCE_RESULT_UNITS

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch


def run_capped(root, program, limit, **expected):
    source, artifact, policy = compile_program(root, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "comprehension-test",
            "--max-comprehension-entries",
            str(limit),
            **expected,
        )


@pytest.mark.parametrize(
    ("dictionary", "initial"), [(False, "[9]"), (True, '{"kept": 9}')]
)
def test_filters_keep_order_and_full_result_skips_entire_overflow_projection(
    tmp_path, dictionary, initial
):
    clauses = 'for row in ["a", "b"] for col in ["1", "skip", "2"] thirsty keep(col)'
    projection = (
        "{label(row, col): value(row, col) " + clauses + "}"
        if dictionary
        else "[value(row, col) " + clauses + "]"
    )
    prefix = "key-a1\n" if dictionary else ""
    second = "key-a2\n" if dictionary else ""
    program = f"""glass keep(col: String) -> Bool {{ pour col; return col != "skip" }}
glass label(row: String, col: String) -> String {{ pour "key-" + row + col; return row + col }}
glass value(row: String, col: String) -> Int {{ pour "value-" + row + col; return 7 }}
drink mut result = {initial}
spillage {{ result = {projection}; pour "unexpected" }}
error (failure) {{ pour failure }}
pour length(result)
"""
    run_capped(
        tmp_path,
        program,
        2,
        output=f"1\n{prefix}value-a1\nskip\n2\n{second}value-a2\n1\n"
        "Comprehension result limit exceeded\n1\n",
    )


def test_exact_boundary_allows_later_filtered_rows_and_resets_per_expression(tmp_path):
    program = """drink items = [n for n in [1, 2, 3] thirsty n != 3]
drink mapping = {s: s for s in ["first", "second", "ignored"] thirsty s != "ignored"}
pour length(items)
pour length(mapping)
pour mapping["second"]
"""
    run_capped(tmp_path, program, 2, output="2\n2\nsecond\n")


def test_zero_limit_allows_empty_results_and_skips_first_projection(tmp_path):
    program = """glass output(value: Int) -> Int { pour "unexpected"; return value }
pour length([output(n) for n in [1] thirsty false])
pour length({"key": output(n) for n in [1] thirsty false})
spillage { drink result = [output(n) for n in [1]] }
error (failure) { pour failure }
"""
    run_capped(
        tmp_path, program, 0, output="0\n0\nComprehension result limit exceeded\n"
    )


@pytest.mark.parametrize(
    "projection",
    [
        "[cell for row in rows() for cell in cells(row)]",
        "{cell for row in rows() for cell in cells(row)}",
        '{"key": cell for row in rows() for cell in cells(row)}',
    ],
)
def test_overflow_closes_nested_iterators_in_order(tmp_path, projection):
    program = f"""glass* rows() -> Unfold[Int] {{
    cleanup {{ yield 1; yield 2 }} finally {{ pour "outer closed" }}
}}
glass* cells(n: Int) -> Unfold[Int] {{
    cleanup {{ yield n; yield n + 1 }} finally {{ pour "inner closed" }}
}}
spillage {{ drink result = {projection} }}
error (failure) {{ pour failure }}
"""
    run_capped(
        tmp_path,
        program,
        1,
        output="inner closed\nouter closed\nComprehension result limit exceeded\n",
    )


def test_imported_comprehension_inherits_the_host_limit(tmp_path):
    (tmp_path / "producer.thirsty").write_text(
        "glass collect() -> Reservoir[Int] { return [item for item in [1, 2]] }\n",
        encoding="utf-8",
    )
    program = """import "producer.thirsty" as producer
spillage { drink result = producer.collect(); pour "unexpected" }
error (failure) { pour failure }
"""
    run_capped(tmp_path, program, 1, output="Comprehension result limit exceeded\n")


def test_launch_uses_host_option_even_with_a_conflicting_environment(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("THIRSTY_JS_MAX_COMPREHENSION_ENTRIES", "0")
    run_capped(tmp_path, "pour length([item for item in [1]])\n", 1, output="1\n")


@pytest.mark.parametrize("value", [-1, True, 1.5, "1", MAX_SEQUENCE_RESULT_UNITS + 1])
def test_comprehension_limit_configuration_rejects_out_of_range_inputs(value):
    with pytest.raises(ValueError, match="max_comprehension_entries"):
        ExecutionLimits(max_comprehension_entries=value)


def test_joined_reference_domain_tightens_admission_for_inflight_comprehensions():
    caller = ExecutionDomain(ExecutionLimits(max_comprehension_entries=4))
    definer = ExecutionDomain(ExecutionLimits(max_comprehension_entries=1))
    try:
        with caller.enter():
            caller.check_comprehension_entry(1)
            with definer.enter():
                with pytest.raises(
                    ValueError, match="Comprehension result limit exceeded"
                ):
                    caller.check_comprehension_entry(1)
            with pytest.raises(ValueError, match="Comprehension result limit exceeded"):
                caller.check_comprehension_entry(1)
            caller.check_comprehension_entry(0)
        with caller.enter():
            caller.check_comprehension_entry(1)
    finally:
        caller.close()
        definer.close()

"""One cumulative allowance for native sequence results on each governed run."""

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.sequences import (
    MAX_SEQUENCE_RESULT_UNITS,
    check_sequence_concatenation,
    repeat_sequence,
)

from .test_function_effect_bounds import compile_program
from .test_js_source_modules import launch


def run_sequences(root, program, units, *, output="", stopped=False):
    source, artifact, policy = compile_program(root, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "sequence-test",
            "--max-total-sequence-units",
            units,
            code=1 if stopped else 0,
            error=TOTAL_SEQUENCE_LIMIT_ERROR if stopped else None,
            output=output,
        )


def test_repetition_concatenation_and_combine_spend_one_allowance(tmp_path):
    # Operators use 23 slots and the six single-item conversions use 6 more.
    program = """import "thirst::collections" as c
drink x = "\U0001f4a7" * 2
drink ys = 2 * [1]
drink a = c.bytes([65]) * 3
drink b = 2 * c.tuple([1])
drink words = "\U0001f4a7" + "!"
drink values = [1] + [2]
drink pair = c.tuple([1]) + c.tuple([2])
drink data = c.bytes([65]) + c.bytes([66])
drink combined = [1, 2] ^ [3]
pour length(words)
pour combined
"""
    run_sequences(tmp_path, program, 29, output="2\n[1, 2, 3]\n")
    run_sequences(tmp_path, program, 28, stopped=True)


@pytest.mark.parametrize(
    ("expression", "cost"),
    [
        ('"\U0001f4a7" + "x"', 3),
        ('3 * "\U0001f4a7"', 6),
        ("[1, 2] * 2", 4),
        ("[1] + [2]", 2),
        ("c.tuple([1, 2]) * 2", 6),
        ("2 * c.bytes([65, 66])", 6),
        ("c.bytes([1]) + c.bytes([2])", 4),
        ("c.tuple([1]) + c.tuple([2])", 4),
        ("[1] ^ [2]", 2),
    ],
)
def test_terminal_stop_cannot_be_caught_or_emit_output(tmp_path, expression, cost):
    program = f"""import "thirst::collections" as c
spillage {{ drink denied = {expression}; pour "leak" }}
error {{ pour "recovered" }}
pour "continued"
"""
    run_sequences(tmp_path, program, cost - 1, stopped=True)


def test_zero_allows_empty_results_numeric_work_and_recoverable_errors(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", "999")
    program = """drink a = "" * 123
drink b = [1] * -1
drink c = "" + ""
spillage { drink too_big = "a" * 1000001 } error { pour 17 + 1 }
pour 5 * 2
pour "x" * 1
"""
    run_sequences(tmp_path, program, 0, stopped=True, output="18\n10\n")


def test_caller_and_imported_calls_share_one_counter(tmp_path):
    (tmp_path / "repeat.thirsty").write_text(
        "glass echo(x: String) -> String { return x * 2 }\n", encoding="utf-8"
    )
    program = """import "repeat.thirsty" as r
drink local = "a" + "b"
pour r.echo("xy")
pour r.echo("z")
"""
    run_sequences(tmp_path, program, 7, stopped=True, output="xyxy\n")


def test_maximum_total_is_exact_and_host_selection_overrides_environment(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", "0")
    run_sequences(tmp_path, 'pour "x" * 2', 2**63 - 1, output="xx\n")


def test_total_limit_is_not_a_shield_option(tmp_path):
    program = 'module status: governed\nshield {\n    pour "ready"\n}\n'
    source, artifact, policy = compile_program(tmp_path, program)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--max-total-sequence-units",
            0,
            code=1,
            output="",
            error="non-shield module",
        )


@pytest.mark.parametrize("value", [-1, True, 1.5, "0", 2**63])
def test_limit_is_exact_nonnegative_signed_integer(value):
    with pytest.raises(ValueError, match="max_total_sequence_units"):
        ExecutionLimits(max_total_sequence_units=value)


def test_join_is_monotonic_and_a_later_run_starts_fresh():
    owner = ExecutionDomain(ExecutionLimits(max_total_sequence_units=6))
    narrower = ExecutionDomain(ExecutionLimits(max_total_sequence_units=4))
    try:
        with pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR):
            with owner.enter():
                assert repeat_sequence("a", 2) == "aa"
                with narrower.enter():
                    check_sequence_concatenation([1], [2])
                with pytest.raises(ExecutionStopped):
                    repeat_sequence("a", 1)
                owner.checkpoint()
        with owner.enter():
            assert repeat_sequence("x", 6) == "xxxxxx"
    finally:
        owner.close()
        narrower.close()


def test_join_rejects_excess_prior_work_before_new_body():
    owner = ExecutionDomain()
    narrower = ExecutionDomain(ExecutionLimits(max_total_sequence_units=1))
    try:
        with pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR):
            with owner.enter():
                repeat_sequence("\U0001f4a7", 1)
                with narrower.enter():
                    pytest.fail("over-budget domain entered")
    finally:
        owner.close()
        narrower.close()


def test_single_result_overflow_does_not_reserve_units():
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=1))
    try:
        with domain.enter():
            with pytest.raises(ValueError, match="concatenation"):
                check_sequence_concatenation("x" * MAX_SEQUENCE_RESULT_UNITS, "x")
            with pytest.raises(ValueError, match="repeat"):
                repeat_sequence("x", MAX_SEQUENCE_RESULT_UNITS + 1)
            for invalid in (-1, True, 1.5, "1"):
                with pytest.raises(ValueError, match="nonnegative"):
                    charge_sequence_result(invalid)
            assert repeat_sequence("a", 1) == "a"
    finally:
        domain.close()

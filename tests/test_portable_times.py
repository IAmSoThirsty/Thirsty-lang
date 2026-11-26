"""Both hosts evaluate a repeat count once and preserve bounded loop semantics."""

import sys

import pytest

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write


def test_repeat_count_conversion_matches_portable_values(tmp_path):
    source = """import "thirst::collections" as collections
drink counts = [0, -2, 3, 2.9, -2.9, true, false, "  +٠_२  ", "𝟑", collections.encode_utf8(" +4 ")]
for count in counts {
    drink mut total = 0
    times count { total = total + 1 }
    pour total
}
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="0\n0\n3\n2\n0\n1\n0\n2\n3\n4\n",
    )


def test_invalid_counts_can_be_recovered_without_entering_body(tmp_path):
    source = """import "thirst::collections" as collections
drink counts = ["+ 1", "²", "1__2", "0x2", "𝟑_", "", none, [1], collections.encode_utf8("٢")]
for count in counts {
    spillage { times count { pour "entered" } }
    error { pour "invalid" }
}
pour "done"
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="invalid\n" * 9 + "done\n"
    )


def test_count_runs_once_and_cleanup_precedes_control_transfer(tmp_path):
    source = """drink mut calls = 0
glass make_count() -> Int {
    calls = calls + 1
    return 10
}
drink mut iteration = 0
times make_count() {
    iteration = iteration + 1
    cleanup {
        thirsty (iteration < 2) { continue }
        thirsty (iteration > 2) { break }
        pour iteration
    } finally { pour iteration + 10 }
}
pour calls
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="11\n2\n12\n13\n1\n",
    )


def test_last_body_result_and_early_return_from_huge_count(tmp_path):
    source = f"""glass early() -> Int effects [] {{
    times {10**100} {{ return 7 }}
    return 0
}}
glass finished() {{ times 2 {{ 9 }} }}
glass skipped() {{ times 0 {{ 9 }} }}
glass stopped() {{ times 2 {{ break }} }}
glass continued() {{ times 2 {{ continue }} }}
pour early()
pour finished()
pour skipped()
pour stopped()
pour continued()
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="7\n9\nNone\nNone\nNone\n",
    )


@pytest.mark.parametrize("body", ["", "continue"])
def test_repeat_iterations_charge_the_step_budget(tmp_path, body):
    source = f"""spillage {{ times {10**100} {{ {body} }} }}
error {{ pour "caught" }}
pour "continued"
"""
    path, artifact, policy = compile_program(tmp_path, source)
    for command, entry in (("run", path), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "test",
            "--max-steps",
            30,
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_denied_count_is_terminal_before_body_and_finalizer(tmp_path):
    source = """import "thirst::env" as env
spillage {
    cleanup {
        times env.get("THIRSTY_REPEAT_FIXTURE") { pour "entered" }
    } finally { pour "finalizer" }
} error { pour "caught" }
"""
    policy = (
        'when action == "import" and target == "thirst::env" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        code=2,
        output="",
        error="governance denied",
    )


def test_repeat_loop_in_dependency_includes_runtime(tmp_path):
    write(
        tmp_path / "counter.thirsty",
        """glass count() -> Int effects [] {
    drink mut sum = 0
    times "+٢" { sum = sum + 1 }
    return sum
}
""",
    )
    source = 'import "counter.thirsty" as counter\npour counter.count()\n'
    run_both(tmp_path, *compile_program(tmp_path, source), output="2\n")


def test_integer_text_limit_counts_leading_unicode_zeroes(tmp_path):
    limit = sys.get_int_max_str_digits()
    if not limit:
        pytest.skip("This Python runtime has no integer text digit limit")
    accepted = "٠" * (limit - 1) + "١"
    refused = "٠" * limit + "١"
    source = f"""times "{accepted}" {{ pour "at limit" }}
spillage {{ times "{refused}" {{ pour "unexpected" }} }}
error {{ pour "over limit" }}
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="at limit\nover limit\n",
    )

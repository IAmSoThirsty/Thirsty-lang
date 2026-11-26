"""Structured loop transfers use lexical targets and preserve cleanup and denial."""

from dataclasses import asdict

import pytest

from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format_program

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write


def test_nested_loops_transfer_only_their_innermost_target(tmp_path):
    source = """drink mut counter = 0
for outer in [1, 2] {
    refill (item in [1, 2, 3, 4]) {
        thirsty (item == 1) { continue }
        thirsty (item == 3) { break }
        pour outer * 10 + item
    }
}
refill (true) {
    counter = counter + 1
    thirsty (counter < 3) { continue }
    break
}
pour counter
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="12\n22\n3\n")


def test_cstyle_continue_runs_cleanup_before_update_and_break_skips_it(tmp_path):
    source = """glass advance(i: Int) -> Int { pour i + 100; return i + 1 }
refill (drink i = 0; i < 4; i = advance(i)) {
    spillage {
        cleanup {
            thirsty (i == 0) { continue }
            thirsty (i == 2) { break }
            pour i
        } finally { pour i + 10 }
    } error { pour "caught" }
}
pour "done"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="10\n100\n1\n11\n101\n12\ndone\n",
    )


def test_update_keeps_header_scope_when_the_body_shadows_counter(tmp_path):
    source = """refill (drink i = 0; i < 2; i = i + 1) {
    pour i
    drink i = 99
    continue
}
pour "done"
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="0\n1\ndone\n")


def test_a_transfer_clears_the_interrupted_iteration_result(tmp_path):
    source = """glass from_for() {
    for i in [1, 2] {
        thirsty (i == 2) { break }
        i
    }
}
glass from_refill() {
    drink mut i = 0
    refill (i < 2) {
        i = i + 1
        thirsty (i == 2) { continue }
        i
    }
}
glass from_three_clauses() {
    refill (drink i = 0; i < 4; i = i + 1) {
        thirsty (i == 1) { break }
        i
    }
}
pour from_for()
pour from_refill()
pour from_three_clauses()
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="None\nNone\nNone\n")


def test_guard_before_continue_narrows_only_paths_that_reach_the_read(tmp_path):
    source = """glass report(rows: Reservoir[Result[String, String]]) {
    for row in rows {
        thirsty (row.is_err) { continue }
        drink valid: String = row.value
        pour valid
    }
}
report([result err("ignore"), result ok("keep")])
"""
    assert not check(source)
    run_both(tmp_path, *compile_program(tmp_path, source), output="keep\n")


def test_policy_denial_in_finalizer_prevents_the_update(tmp_path):
    source = """import "thirst::env" as env
glass advance(i: Int) -> Int { pour "unexpected update"; return i + 1 }
refill (drink i = 0; i < 3; i = advance(i)) {
    spillage {
        cleanup { continue } finally { env.get("THIRSTY_LOOP_FIXTURE") }
    } error { pour "unexpected recovery" }
}
pour "continued"
"""
    rules = (
        'when action == "import" and target == "thirst::env" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, rules),
        code=2,
        output="",
        error="governance denied",
    )


def test_step_exhaustion_bypasses_a_finalizer_that_would_break(tmp_path):
    source = """refill (true) {
    cleanup {
        refill (true) { continue }
    } finally { break }
}
pour "unexpected"
"""
    path, artifact, policy = compile_program(tmp_path, source)
    for host, entry in (("run", path), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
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


@pytest.mark.parametrize(
    "source",
    [
        "break",
        "continue",
        "for i in [1] { glass child() { break } }",
        "for i in [1] { drink child = glass() { continue } }",
        "for i in [1] { morph child() { continue } }",
    ],
)
def test_invalid_transfer_has_a_lexical_diagnostic(source):
    _, diagnostics, _ = _check_source(source)
    assert any(
        item.code == "E901" and "requires an enclosing loop" in item.message
        for item in diagnostics
    )


def test_contextual_words_and_formatter_round_trip(tmp_path):
    source = """drink break = 12
glass continue(n: Int) -> Int { return n + break }
(break);
refill (drink i = 0; i < 3; i = i + 1) {
    thirsty (i == 0) { continue }
    pour continue(i)
    break;
    (break)
}
"""
    original = parse(source)
    formatted = format_program(original)
    reparsed = parse(formatted)

    def without_spans(fields):
        return {name: value for name, value in fields if name != "span"}

    assert asdict(original, dict_factory=without_spans) == asdict(
        reparsed,
        dict_factory=without_spans,
    )
    assert format_program(reparsed) == formatted
    run_both(tmp_path, *compile_program(tmp_path, formatted), output="13\n")


def test_reference_times_handles_loop_control(tmp_path):
    source = write(
        tmp_path / "program.thirsty",
        """drink mut i = 0
times 6 {
    i = i + 1
    thirsty (i < 3) { continue }
    thirsty (i == 4) { break }
    pour i
}
pour i
""",
    )
    policy = write(tmp_path / "allow.tarl", "when true => ALLOW\n")
    launch(tmp_path, "run", source, "--policy", policy, output="3\n4\n")

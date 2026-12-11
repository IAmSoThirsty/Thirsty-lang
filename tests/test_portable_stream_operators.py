"""Portable lazy stream demand, ownership, and teardown."""

import pytest

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch

IMPORT = 'import "thirst::iter" as iter\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
ITER_POLICY = 'when action == "import" and target == "thirst::iter" => ALLOW\n'


def test_lazy_pipeline_replays_closes_upstream_and_never_pulls_past_limit(tmp_path):
    source = (
        IMPORT
        + """glass* numbers() -> Unfold[Int] {
    cleanup {
        for n in [1, 2, 3, 4] { pour n; yield n }
    } finally { pour "upstream closed" }
}
glass even(n: Int) -> Bool effects [] { return n % 2 == 0 }
glass scale(n: Int) -> Int effects [] { return n * 10 }
drink selected: Unfold[Int] = iter.take(iter.map(iter.filter(numbers(), even), scale), 1)
for n in iter.take(selected, 0) { pour "unexpected" }
pour "constructed"
for n in selected { pour n }
for n in selected { pour n; break }
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ITER_POLICY + STDOUT),
        output="constructed\n1\n2\n20\nupstream closed\n1\n2\n20\nupstream closed\n",
    )


def test_ordinary_transform_failures_finalize_and_leave_recovery_available(tmp_path):
    source = (
        IMPORT
        + """glass* numbers() -> Unfold[Int] {
    cleanup { yield 1; pour "unexpected pull" } finally { pour "upstream closed" }
}
glass transform(n: Int) { throw "callback error" }
glass invalid(n: Int) -> Int { return n }
spillage { for item in iter.map(numbers(), transform) { pour "unexpected output" } }
error (err) { pour err }
spillage { for item in iter.filter(numbers(), invalid) { pour "unexpected output" } }
error { pour "predicate refused" }
spillage { iter.take(numbers(), -1) }
error { pour "count refused" }
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ITER_POLICY + STDOUT),
        output="upstream closed\ncallback error\nupstream closed\npredicate refused\ncount refused\n",
    )


@pytest.mark.parametrize("restricted", ["creator", "consumer"])
def test_lazy_callback_inherits_both_authority_frames(tmp_path, restricted):
    policy = (
        ITER_POLICY
        + STDOUT
        + 'when action == "import" and target == "thirst::env" => ALLOW\n'
        + 'when action == "read" and target == "thirst::env.get:THIRSTY_STREAM_VAR" => ALLOW\n'
    )
    source = (
        IMPORT
        + """import "thirst::env" as env
glass* numbers() -> Unfold[Int] {
    cleanup { yield 1 } finally { pour "unexpected cleanup" }
}
glass callback(n: Int) -> Int {
    env.get("THIRSTY_STREAM_VAR", "unused")
    return n
}
"""
    )
    if restricted == "creator":
        source += """glass create(values: Unfold[Int]) -> Unfold[Int] effects [] {
    return iter.map(values, callback)
}
for item in create(numbers()) { pour item }
"""
    else:
        source += """glass consume(values: Unfold[Int]) effects [] {
    for item in values {}
}
consume(iter.map(numbers(), callback))
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        code=2,
        output="",
        error="governance denied",
    )


def test_rejected_items_charge_steps_and_terminal_stop_abandons_upstream(tmp_path):
    source = (
        IMPORT
        + """glass* repeated() -> Unfold[Int] {
    cleanup { refill (true) { yield 1 } } finally { pour "unexpected cleanup" }
}
glass discard(n: Int) -> Bool effects [] { return false }
spillage { for item in iter.filter(repeated(), discard) { pour "unexpected item" } }
error { pour "unexpected recovery" }
"""
    )
    entry, artifact, policy = compile_program(tmp_path, source, ITER_POLICY + STDOUT)
    for host, program in (("run", entry), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            140,
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_file_line_pipeline_runs_without_guest_generators_and_honors_demand(tmp_path):
    (tmp_path / "events.txt").write_bytes(b"ok\n\xff\n")
    source = (
        IMPORT
        + """import "thirst::file_lines" as files
glass label(line: String) -> String effects [] { return "event " + line }
drink first: Unfold[String] = iter.take(iter.map(files.read("events.txt", 3), label), 1)
for message in first { pour message }
"""
    )
    policy = (
        ITER_POLICY
        + STDOUT
        + 'when action == "import" and target == "thirst::file_lines" => ALLOW\n'
        + 'when action == "read" and target == "thirst::file_lines.read:events.txt" => ALLOW\n'
    )
    run_both(tmp_path, *compile_program(tmp_path, source, policy), output="event ok\n")

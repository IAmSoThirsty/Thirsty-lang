"""Portable lazy producers exercise actual reference and Node launchers."""

import os

import pytest

from utf.thirsty_lang.cli import _check_source

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_stdin import assert_result, invoke
from .test_js_source_modules import launch, write

IMPORT = 'import "thirst::iter" as iter\n'
ALLOW_IMPORT = 'when action == "import" and target == "thirst::iter" => ALLOW\n'
ALLOW_STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
ALLOW_STDIN = 'when action == "read" and target == "stdin" => ALLOW\n'
DENY = "when true => DENY\n"
ALLOW = ALLOW_IMPORT + ALLOW_STDOUT + DENY


def test_checker_refuses_member_access_on_a_known_unfold():
    _, errors, _ = _check_source(
        IMPORT
        + "glass stop(state) { return none }\n"
        + "drink values = iter.unfold(0, stop)\n"
        + "values.advance\n"
    )
    assert any("Unfold has no exposed members" in error.format() for error in errors)


def test_unfold_is_lazy_and_each_traversal_starts_with_the_seed(tmp_path):
    source = IMPORT + """drink mut calls = 0
glass step(n: Int) {
    calls = calls + 1
    thirsty (n == 3) { return none }
    return [n * n, n + 1]
}
drink sequence: Unfold = iter.unfold(0, step)
pour calls
for v in sequence { pour v; break }
pour calls
pour [v for v in sequence thirsty v > 0]
pour calls
drink index = {"last": v for v in sequence thirsty v == 4}
pour index["last"]
pour calls
pour sequence
pour sequence == sequence
pour sequence == iter.unfold(0, step)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="0\n0\n1\n[1, 4]\n5\n4\n9\nUnfold()\nTrue\nFalse\n",
    )


def test_unfold_end_is_distinct_from_yielding_none(tmp_path):
    source = IMPORT + """glass step(n: Int) {
    thirsty (n == 0) { return [none, 1] }
    return none
}
drink rows = [item for item in iter.unfold(0, step)]
pour length(rows)
thirsty (rows[0] == none) { pour "present none" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="1\npresent none\n",
    )


def test_malformed_steps_and_counterfeit_unfold_are_refused(tmp_path):
    source = IMPORT + """glass wrong(state) { return [state] }
glass not_list(state) { return {"item": state, "next_state": state} }
glass typed(value: Unfold) { return value }
drink counterfeit: Any = {"initial": 0, "advance": wrong}
spillage { typed(counterfeit) } error { pour "counterfeit denied" }
spillage { iter.unfold(0, 1) } error { pour "callable required" }
spillage { for item in iter.unfold(0, wrong) {} } error { pour "length checked" }
spillage { for item in iter.unfold(0, not_list) {} } error { pour "shape checked" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="counterfeit denied\ncallable required\nlength checked\nshape checked\n",
    )


def test_unfold_contract_holds_at_variable_and_struct_field_boundaries(tmp_path):
    source = IMPORT + """struct Batch { entries: Unfold }
glass step(n: Int) {
    thirsty (n > 0) { return none }
    return [8, n + 1]
}
drink live: Unfold = iter.unfold(0, step)
drink mut current: Unfold = live
drink counterfeit: Any = {"initial": 0, "advance": step}
spillage { drink bad: Unfold = counterfeit; pour "unexpected" }
error { pour "initializer denied" }
spillage { current = counterfeit; pour "unexpected" }
error { pour "assignment denied" }
drink batch = Batch(current)
spillage { Batch(counterfeit); pour "unexpected" }
error { pour "constructor denied" }
spillage { batch.entries = counterfeit; pour "unexpected" }
error { pour "field assignment denied" }
pour [item for item in batch.entries]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output=(
            "initializer denied\nassignment denied\nconstructor denied\n"
            "field assignment denied\n[8]\n"
        ),
    )


@pytest.mark.parametrize(
    "restriction", ["import", "policy", "creator", "definer", "consumer"]
)
def test_unfold_governance_applies_at_creation_and_pull(tmp_path, restriction):
    source = IMPORT + """glass publish(state) effects [write "stdout"] {
    pour "unexpected"
    return none
}
"""
    if restriction == "creator":
        source += """glass recipe() -> Unfold effects [] {
    return iter.unfold(0, publish)
}
drink values = recipe()
"""
    elif restriction == "definer":
        source += """glass make() effects [] {
    glass step(state) { return publish(state) }
    return step
}
drink values = iter.unfold(0, make())
"""
    else:
        source += "drink values = iter.unfold(0, publish)\n"
    if restriction == "consumer":
        source += "glass consume(values: Unfold) effects [] { for item in values {} }\n"
        action = "consume(values)"
    else:
        action = "for item in values {}"
    source += f'spillage {{ {action} }} error {{ pour "caught" }}\n'
    policy = DENY if restriction == "import" else ALLOW_IMPORT + DENY
    if restriction in ("creator", "definer", "consumer"):
        policy = ALLOW
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        output="",
        code=2,
        error="governance denied",
    )


def test_transitive_source_module_can_export_an_unfold(tmp_path):
    write(
        tmp_path / "source.thirsty",
        IMPORT + """glass step(n: Int) {
    thirsty (n > 2) { return none }
    return [n, n + 1]
}
drink values = iter.unfold(0, step)
""",
    )
    source = """import "source.thirsty" as source
drink sequence: Unfold = source.values
pour [n for n in sequence]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="[0, 1, 2]\n",
    )


def test_unfold_pulls_share_the_host_step_budget(tmp_path):
    source = IMPORT + """glass forever(n: Int) effects [] { return [n, n + 1] }
spillage { drink filtered = [n for n in iter.unfold(0, forever) thirsty false] }
error { pour "caught" }
pour "continued"
"""
    entry, artifact, policy = compile_program(tmp_path, source, ALLOW)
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
            50,
            code=1,
            error="step limit exceeded",
            output="",
        )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_break_leaves_unrequested_stdin_lines_in_pipe(tmp_path, host):
    source = IMPORT + """glass next_line(state) effects [read "stdin"] {
    drink mut line: String
    sip line
    return [line, state]
}
for line in iter.unfold(none, next_line) {
    pour line
    break
}
"""
    entry, artifact, policy = compile_program(
        tmp_path, source, ALLOW_IMPORT + ALLOW_STDOUT + ALLOW_STDIN + DENY
    )
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as stream:
            stream.write(b"first\nremaining\n")
        result = invoke(
            host, entry if host == "run" else artifact, policy, stdin=reader
        )
        assert_result(result, 0, b"first\n")
        assert os.read(reader, 128) == b"remaining\n"
    finally:
        os.close(reader)

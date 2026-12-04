"""Exhaustive enum dispatch, flow joins and authority on both installed hosts."""

import shutil

import pytest

from tests.test_function_effect_bounds import compile_program, run_both
from tests.test_js_source_modules import build, policy_file, run, write
from utf.thirsty_lang.cli import _check_source, _parse_source
from utf.thirsty_lang.formatter import format_program

DECLARE = "enum State { Start, Running, Stop }\n"
POLICY = 'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'


@pytest.mark.parametrize(
    ("source", "diagnostic"),
    [
        ("match (State.Start) as State { case Start {} }", "missing Running, Stop"),
        (
            "match (State.Start) as State { case Start {} case Running {} case Wrong {} }",
            "Unknown cases in State: Wrong",
        ),
        (
            "match (State.Start) as State { case Start {} case Start {} case Stop {} }",
            "duplicate case labels",
        ),
        (
            "match (1) as State { case Start {} case Running {} case Stop {} }",
            "value of the selected enum",
        ),
        (
            "enum Other { Start, Running, Stop }\n"
            "match (Other.Start) as State { case Start {} case Running {} case Stop {} }",
            "value of the selected enum",
        ),
        (
            "match (State.Start) as State.Stop { case Start {} case Running {} case Stop {} }",
            "requires an enum constructor",
        ),
        ("match (State.Start) as State {}", "at least one case"),
        ("match () as State { case Start {} }", "one positional subject"),
        ("match (State.Start) as State { case Start 1 }", "LBRACE"),
    ],
)
def test_match_checker_and_parser_diagnostics(source, diagnostic):
    _, errors, _ = _check_source(DECLARE + source)
    assert any(diagnostic.lower() in item.message.lower() for item in errors), errors


def test_match_requires_assignment_on_every_continuing_case():
    source = (
        DECLARE
        + """glass decide(state: State) -> Int {
    drink mut outcome: Int
    match (state) as State {
        case Start { outcome = 1 }
        case Running {}
        case Stop { return 0 }
    }
    return outcome
}
"""
    )
    _, errors, _ = _check_source(source)
    assert any(item.code == "E023" and "Void" in item.message for item in errors), (
        errors
    )


def test_all_paths_assign_or_return_and_subject_is_evaluated_once(tmp_path):
    source = (
        DECLARE
        + """glass choose() -> State {
    pour "evaluated"
    return State.Running
}
glass decide(state: State) -> Int {
    drink mut outcome: Int
    match (state) as State {
        case Running { drink step: Int = 2; outcome = step }
        case Stop { return 0 - 1 }
        case Start { outcome = 1 }
    }
    return outcome
}
glass completion(state: State) -> Int {
    match (state) as State {
        case Start { 7 }
        case Running { 8 }
        case Stop { 9 }
    }
}
glass match(value: Int) -> Int { return value + 100 }
pour decide(choose())
pour decide(State.Stop)
pour completion(State.Start)
pour match(5)
"""
    )
    ast, diagnostics, _ = _parse_source(source)
    assert not diagnostics
    formatted = format_program(ast)
    reparsed, diagnostics, _ = _parse_source(formatted)
    assert not diagnostics
    assert format_program(reparsed) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted, POLICY),
        output="evaluated\n2\n-1\n7\n105\n",
    )


def test_dynamic_subject_and_coverage_checked_before_entering_any_branch(tmp_path):
    source = (
        DECLARE
        + """enum Other { Start, Running, Stop }
drink late_type: Any = State
drink other: Any = Other.Start
drink text: Any = "Start"
drink wrong_type: Any = State.Start
spillage {
    match (State.Start) as late_type { case Start { pour "partial entered" } }
} error { pour "partial refused" }
spillage {
    match (other) as State {
        case Start { pour "foreign entered" }
        case Running { pour "foreign entered" }
        case Stop { pour "foreign entered" }
    }
} error { pour "foreign refused" }
spillage {
    match (text) as State {
        case Start { pour "string entered" }
        case Running { pour "string entered" }
        case Stop { pour "string entered" }
    }
} error { pour "string refused" }
spillage {
    match (State.Start) as wrong_type { case Start { pour "nonconstructor entered" } }
} error { pour "nonconstructor refused" }
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, POLICY),
        output="partial refused\nforeign refused\nstring refused\nnonconstructor refused\n",
    )


def test_match_respects_loop_control_and_generator_suspension(tmp_path):
    source = (
        DECLARE
        + """glass* walk() -> Unfold[Int] {
    refill (state in [State.Start, State.Running, State.Stop, State.Start]) {
        match (state) as State {
            case Start { yield 1; continue }
            case Running { yield 2 }
            case Stop { break }
        }
        yield 20
    }
}
refill (item in walk()) { pour item }
"""
    )
    run_both(tmp_path, *compile_program(tmp_path, source, POLICY), output="1\n2\n20\n")


def test_qualified_enum_names_preserve_import_identity(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for portable enum matching")
    root = tmp_path / "app"
    dep = write(root / "states.thirsty", DECLARE)
    source = write(
        root / "app.thirsty",
        'import "states.thirsty" as first\nimport "states.thirsty" as second\n'
        "drink other: Any = second.State.Start\n"
        "spillage { match (other) as first.State { case Start { pour 0 }"
        ' case Running {} case Stop {} } } error { pour "foreign refused" }\n'
        "match (first.State.Running) as first.State { case Start {}"
        " case Running { pour 1 } case Stop {} }\n",
    )
    policy = policy_file(root, dep)
    for program in (source, build(root, source, policy)):
        run(root, program, policy, output="foreign refused\n1\n")


@pytest.mark.parametrize(
    ("variant", "code", "output", "error"),
    [("Start", 0, "24\n", None), ("Stop", 2, "", "declared bound")],
)
def test_only_selected_case_dispatches_and_effect_bounds_still_apply(
    tmp_path, variant, code, output, error
):
    source = (
        DECLARE
        + """glass publish() -> Int effects [write "stdout"] {
    pour "denied"
    return 0
}
glass decide(state: State, action: Callable[Int]) -> Int effects [] {
    match (state) as State {
        case Start { return 24 }
        case Running { return 30 }
        case Stop { return action() }
    }
}
"""
        + f"pour decide(State.{variant}, publish)\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, POLICY),
        code=code,
        output=output,
        error=error,
    )

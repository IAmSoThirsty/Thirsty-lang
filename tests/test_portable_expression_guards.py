"""Portable guarded expressions retain conditional evaluation and authority."""

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_condition_runs_first_once_and_false_path_skips_the_value(tmp_path):
    source = """drink mut trace: String = ""
glass value() -> Int { trace = trace + "V"; return 7 }
glass decide(gate: Any) -> Any { trace = trace + "C"; return gate }
glass broken() -> Bool { throw "bad condition" }

pour (thirst value() quench decide(true))
pour (thirst value() quench decide(false))
pour (thirst value() quench decide([]))
pour (thirst value() quench decide([0]))
spillage { thirst value() quench broken() }
error { pour "condition failed" }
pour trace
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="7\nNone\nNone\n7\ncondition failed\nCVCCCV\n",
    )


def test_formatter_keeps_operators_outside_the_guard_condition(tmp_path):
    source = """glass stage(value: Any) -> String { return "seen" }
pour ((thirst 4 quench true) | stage)
pour (1 + (thirst 2 quench true) * 3)
pour ((thirst [4] quench true)[0])
pour (thirst (thirst 6 quench true) quench (thirst true quench true))
"""
    ast, diagnostics, _ = _check_source(source)
    assert not diagnostics
    rendered = format(ast)
    reparsed, diagnostics, _ = _check_source(rendered)
    assert not diagnostics
    assert format(reparsed) == rendered
    for label, text in (("original", source), ("formatted", rendered)):
        directory = tmp_path / label
        run_both(
            directory,
            *compile_program(directory, text),
            output="seen\n7\n4\n6\n",
        )


def test_true_path_narrows_stable_optional_and_result_values(tmp_path):
    source = """glass next_count(maybe: Quenched[Int]) {
    drink count = condense maybe
    return thirst count + 1 quench count != none
}

glass increase(response: Result[Int, String]) {
    return thirst response.value + 1 quench response.is_ok
}

glass nothing() -> Void { return thirst 4 quench false }
drink exact: Int = thirst 11 quench true
pour exact
pour next_count(quenched(4))
pour next_count(quenched())
pour increase(result ok(7))
pour increase(result err("unavailable"))
pour nothing()
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="11\n5\nNone\n8\nNone\nNone\n",
    )


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ('pour (thirst 4 quench "yes")', "E024"),
        ("glass choose(flag: Bool) -> Int { return thirst 4 quench flag }", "E023"),
        ("pour (thirst missing quench false)", "E011"),
        (
            "glass only_int(value: Int) -> Int { return value }\n"
            "glass choose(maybe: Quenched[Int]) {\n"
            "    drink mut value = condense maybe\n"
            "    return thirst only_int(value) quench value != none\n"
            "}",
            "E021",
        ),
        (
            "glass choose(maybe: Quenched[Int]) {\n"
            "    drink value = condense maybe\n"
            "    drink selected = thirst value + 1 quench value != none\n"
            "    drink exact: Int = value\n"
            "}",
            "E021",
        ),
    ],
)
def test_guard_does_not_erase_static_diagnostics(source, code):
    _, diagnostics, _ = _check_source(source)
    assert any(item.code == code for item in diagnostics), diagnostics


def test_guard_checks_normal_effect_bounds_when_it_takes_the_value(tmp_path):
    source = """glass publish(label: String) -> Int effects [write "stdout"] {
    pour label
    return 1
}
glass choose(flag: Bool, callback: Any) effects [] {
    return thirst ("protected" | callback) quench flag
}
choose(false, publish)
pour "skipped"
spillage { choose(true, publish) } error { pour "unexpected recovery" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="skipped\n",
        error="declared bound",
    )


def test_only_a_taken_guard_requests_governed_admission(tmp_path):
    work = tmp_path / "guest"
    source, artifact, policy = compile_program(
        work,
        """module guarded: governed
glass publish() requires true { pour "unreachable" }
glass select(flag: Bool) { return thirst publish() quench flag }
select(false)
pour "skipped"
spillage { select(true) } error { pour "unexpected recovery" }
""",
        'when action == "publish" => DENY\n'
        'when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    for command, entry, host in (
        ("run", source, "reference"),
        ("run-js", artifact, "node"),
    ):
        archive_path = tmp_path / f"{host}.sqlite3"
        launch(
            work,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--audit-db",
            archive_path,
            "--require-audit",
            output="skipped\n",
            code=2,
            error="governance denied",
        )
        with TarlAuditArchive(str(archive_path), create=False) as archive:
            assert archive.verify_chain().valid
            denied = list(archive.query(verdict="DENY"))
        assert len(denied) == 1
        assert denied[0].matched_condition == 'action == "publish"'
        assert denied[0].launch_binding.host == host

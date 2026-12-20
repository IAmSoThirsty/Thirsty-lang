"""End-to-end exercises for portable tests, report publication and propagation."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program, run_both
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch
from .test_stdout_receipts import inspect

IMPORT = 'import "thirst::test" as checks\n'
ADMIT = 'when action == "import" and target == "thirst::test" => ALLOW\n'
REPORT = 'when action == "write" and STARTS_WITH(target, "thirst::test.") => ALLOW\n'
PRINT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"
SECRET = "private-marker-240"
READY = 'when action == "write" and target == "thirst::test.it:ready" => ALLOW\n'


def test_installed_helper_rejects_noncallable():
    check = STDLIB_MODULES["thirst::test"]()["assert_raises"]
    with pytest.raises(TypeError, match="callable"):
        check(17)


@pytest.mark.parametrize(
    "method,args",
    [("assert_eq", (SECRET, "different")), ("assert_ne", (SECRET, SECRET))],
)
def test_failed_assertion_never_formats_private_operands(method, args):
    with pytest.raises(AssertionError) as error:
        STDLIB_MODULES["thirst::test"]()[method](*args)
    assert SECRET not in str(error.value)


def test_checked_values_and_callbacks_need_no_write(tmp_path):
    src = IMPORT + """drink raises = checks.assert_raises
drink equal = checks.assert_eq
drink marks = []
glass fail(x) { push(marks, x)
    return 1 / 0
}
glass normal() { return 1 }
raises(fail, 7)
equal(marks, [7])
equal(equal({"x": [1.0, "é"]}, {"x": [1, "é"]}), none)
checks.assert_ne(["💧"], ["water"])
checks.assert_true([false])
raises(checks.assert_true, [])
raises(checks.assert_true, {})
raises(checks.assert_true, 0)
raises(equal, 1, 2)
raises(equal, true, 1)
raises(checks.assert_ne, false, 0)
raises(raises, normal)
raises(raises, 17)
"""
    run_both(tmp_path, *compile_program(tmp_path, src, ADMIT + DENY), output="")


def test_failed_assertions_recover_without_exposing_values(tmp_path):
    src = IMPORT + """glass nothing() { return none }
spillage { checks.assert_eq("private-marker-240", "other") } error { pour "unequal" }
spillage { checks.assert_ne("x", "x") } error { pour "equal" }
spillage { checks.assert_true(none) } error { pour "empty" }
spillage { checks.assert_raises(nothing) } error { pour "no failure" }
spillage { checks.assert_raises(42) } error { pour "invalid" }
spillage { checks.assert_true() } error { pour "arity" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, src, ADMIT + PRINT + DENY),
        output="unequal\nequal\nempty\nno failure\ninvalid\narity\n",
    )


@pytest.mark.parametrize(
    "call,label",
    [
        ('assert_eq("private-marker-240", "other")', "AssertionError"),
        ('assert_ne("private-marker-240", "private-marker-240")', "AssertionError"),
        ("assert_true(false)", "AssertionError"),
        ("assert_raises(ok)", "Expected exception"),
        ("assert_raises(42)", "callable"),
    ],
)
def test_uncaught_assertion_is_unsuccessful(tmp_path, call, label):
    src = IMPORT + "glass ok() { return 1 }\nchecks." + call + '\npour "continued"\n'
    source, artifact, policy = compile_program(tmp_path, src)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--authority",
            "operator",
            "--policy",
            policy,
            code=1,
            output="",
            error=label,
        )
        assert SECRET not in result.stderr


@pytest.mark.parametrize("method,prefix", [("describe", "\n  "), ("it", "    ✓ ")])
def test_broker_derives_report_target_and_rejects_mixed_records(method, prefix):
    policy = (
        ADMIT
        + f'when action == "write" and target == "thirst::test.{method}:{SECRET}" => ALLOW\n'
        + DENY
    )
    text = prefix + SECRET
    for op in ("check-write", "write"):
        request = dict(envelope(policy, op), report=method, text=text)
        assert exchange(request) == (
            0,
            (text + "\n").encode() if op == "write" else b"",
            "",
        )
        assert exchange(request, private_json=True)[:2] == (1, b"")
        for fields in (
            {"text": 42},
            {"text": SECRET},
            {"report": None},
            {"report": True},
            {"report": "assert_eq"},
            {"log": "info"},
            {"target": "stdout"},
            {"report": "info", "text": "[INFO] " + SECRET},
        ):
            code, out, error = exchange({**request, **fields})
            assert (code, out) == (1, b"") and SECRET not in error
        for fields in (
            {"text": text + "!"},
            {"policy": REPORT + DENY},
            {"policy": ADMIT + PRINT + DENY},
        ):
            code, out, error = exchange({**request, **fields})
            assert (code, out) == (2, b"") and SECRET not in error
        for other in ("check-read-stdin", "import", "source-import"):
            assert exchange(dict(request, op=other))[:2] == (1, b"")


def test_combined_reports_aliased_levels_and_empty_label(tmp_path):
    policy = (
        ADMIT
        + 'when action == "import" and target == "thirst::log" => ALLOW\n'
        + READY
        + 'when action == "write" and target in ["thirst::test.describe", "thirst::log.info:go"] => ALLOW\n'
        + DENY
    )
    src = IMPORT + """import "thirst::log" as log
drink suite = checks.describe
drink report = checks.it
suite("")
log.info("go")
checks.assert_eq(report("ready"), none)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, src, policy),
        output="\n  \n[INFO] go\n    ✓ ready\n",
    )


def test_shared_report_display_for_nontext_and_cycles(tmp_path):
    src = IMPORT + """checks.describe([true, none])
checks.it(checks.it)
drink loop = []
push(loop, loop)
checks.it(loop)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, src, ADMIT + REPORT + DENY),
        output="\n  [True, None]\n    ✓ <callable>\n    ✓ [[...]]\n",
    )


@pytest.mark.parametrize(
    "call",
    [
        'checks.assert_raises(checks.it, "private-marker-240")',
        'checks.assert_raises(checks.describe, "private-marker-240")',
        'checks.assert_raises(publish, "private-marker-240")',
    ],
)
def test_denial_in_callback_is_fatal_and_private(tmp_path, call):
    src = (
        IMPORT
        + "glass publish(x) { pour x }\nspillage { "
        + call
        + ' } error { checks.it("ready") }\nchecks.it("ready")\n'
    )
    source, artifact, policy = compile_program(tmp_path, src, ADMIT + READY + DENY)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            policy,
            "--authority",
            "operator",
            code=2,
            output="",
            error="governance denied",
        )
        assert SECRET not in result.stderr


def test_effect_intersection_survives_assert_raises(tmp_path):
    src = IMPORT + """glass restrict(cb) effects [write "thirst::test.it:ready"] {
    checks.assert_raises(cb, "private-marker-240")
}
restrict(checks.it)
checks.it("ready")
"""
    source, artifact, policy = compile_program(tmp_path, src, ADMIT + REPORT + DENY)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            policy,
            "--authority",
            "operator",
            code=2,
            output="",
            error="governance denied",
        )
        assert SECRET not in result.stderr


def test_terminal_call_depth_is_not_an_expected_exception(tmp_path):
    src = IMPORT + """glass recur() { return recur() }
checks.assert_raises(recur)
checks.it("ready")
"""
    source, artifact, policy = compile_program(tmp_path, src)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            policy,
            "--authority",
            "ops",
            "--max-call-depth",
            7,
            code=1,
            output="",
            error="call depth",
        )


def test_budget_charges_utf8_prefix_and_line_end(tmp_path):
    src = IMPORT + 'checks.describe("suite")\nchecks.it("💧")\n'
    source, artifact, policy = compile_program(tmp_path, src, ADMIT + REPORT + DENY)
    expected = "\n  suite\n    ✓ 💧\n"
    for cmd, entry in (("run", source), ("run-js", artifact)):
        args = (
            cmd,
            entry,
            "--policy",
            policy,
            "--authority",
            "ops",
            "--max-stdout-bytes",
        )
        launch(tmp_path, *args, len(expected.encode()), output=expected)
        launch(
            tmp_path,
            *args,
            len(expected.encode()) - 1,
            code=1,
            output="\n  suite\n",
            error="stdout byte limit",
        )


def test_report_module_policy_and_purity(tmp_path):
    run_both(
        tmp_path,
        *compile_program(tmp_path, IMPORT + "checks.assert_true(true)\n", DENY),
        code=2,
        output="",
        error="governance denied",
    )
    src = (
        "module tests: pure\n"
        + IMPORT
        + 'checks.assert_true(true)\nchecks.it("private-marker-240")\n'
    )
    source, artifact, policy = compile_program(tmp_path, src)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            policy,
            "--authority",
            "ops",
            code=1,
            output="",
            error="pure",
        )
        assert SECRET not in result.stderr


@pytest.mark.parametrize("phase", ["intent", "outcome", "success"])
@pytest.mark.parametrize("host", ["run", "run-js"])
def test_required_receipts_through_callback(tmp_path, host, phase):
    guest = tmp_path / "app"
    guest.mkdir()
    policy = ADMIT + REPORT + DENY
    src = IMPORT + """glass publish(x) {
    checks.it(x)
    checks.assert_true(false)
}
checks.assert_raises(publish,"private-marker-240")
checks.describe("complete")
"""
    source, artifact, rules = compile_program(guest, src, policy)
    db = tmp_path / "operator.sqlite3"
    TarlAuditArchive(str(db)).close()
    if phase != "success":
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "CREATE TRIGGER reject_record BEFORE INSERT ON stdout_events "
                f"WHEN NEW.phase = '{phase}' "
                "BEGIN SELECT RAISE(ABORT, 'journal unavailable'); END"
            )
    first = "    ✓ " + SECRET + "\n"
    code, output, outcomes = {
        "intent": (2, "", []),
        "outcome": (1, first, ["unresolved"]),
        "success": (0, first + "\n  complete\n", ["flushed", "flushed"]),
    }[phase]
    result = launch(
        guest,
        host,
        source if host == "run" else artifact,
        "--policy",
        rules,
        "--authority",
        "operator",
        "--audit-db",
        db,
        "--require-audit",
        code=code,
        output=output,
    )
    view = inspect(db)
    assert view["valid"] and [item["outcome"] for item in view["receipts"]] == outcomes
    assert (
        SECRET not in result.stderr
        and SECRET not in json.dumps(view)
        and SECRET.encode() not in db.read_bytes()
    )
    with TarlAuditArchive(str(db), create=False, read_only=True) as archive:
        assert archive.verify_chain().valid


def test_examples_in_both_guides(tmp_path):
    docs = Path(__file__).resolve().parents[1] / "docs"
    samples = []
    for name, heading, fence in (
        ("GENERAL_PURPOSE_LANGUAGE.md", "Governed tests", "~~~"),
        ("THIRSTY_LANG_UTF_101.md", "Run a test on both hosts", chr(96) * 3),
    ):
        s = (
            (docs / name)
            .read_text(encoding="utf8")
            .split("### " + heading + "\n", 1)[1]
        )
        samples.append(s.split(fence + "thirsty\n", 1)[1].split(fence, 1)[0])
    assert samples[0] == samples[1]
    run_both(
        tmp_path,
        *compile_program(tmp_path, samples[0], ADMIT + READY + DENY),
        output="    ✓ ready\n",
    )

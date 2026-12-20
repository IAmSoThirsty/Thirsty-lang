"""Real reference and governed Node runs for method-specific log publication."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from utf.tarl.archive import TarlAuditArchive

from .test_function_effect_bounds import compile_program, run_both
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch
from .test_stdout_receipts import inspect

IMPORT = 'import "thirst::log" as log\n'
ADMIT = 'when action == "import" and target == "thirst::log" => ALLOW\n'
LOG = 'when action == "write" and STARTS_WITH(target, "thirst::log.") => ALLOW\n'
PRINT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"
SECRET = "private:sentinel-239"


def test_levels_order_aliases_and_return_value(tmp_path):
    src = IMPORT + """drink warn = log.warn
drink result = log.info("hello")
warn("café 💧")
log.error("bad\\nline")
log.debug("")
pour result
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, src, ADMIT + LOG + PRINT + DENY),
        output="[INFO] hello\n[WARN] café 💧\n[ERROR] bad\nline\n[DEBUG] \nNone\n",
    )


def test_message_sensitive_rule_and_suppressed_denial(tmp_path):
    policy = (
        ADMIT
        + 'when action == "write" and target == "thirst::log.info:public" => ALLOW\n'
        + PRINT
        + DENY
    )
    text = (
        IMPORT
        + 'log.info("public")\nspillage { log.info("'
        + SECRET
        + '\\nextra") } error { pour "caught" }\n'
    )
    source, artifact, rules = compile_program(tmp_path, text, policy)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            rules,
            "--authority",
            "operator",
            code=2,
            output="[INFO] public\n",
            error="thirst::log.info",
        )
        assert SECRET not in result.stderr and "extra" not in result.stderr


@pytest.mark.parametrize(
    "scope", ["stdout", "thirst::log.info", "thirst::log.debug:private:sentinel-239"]
)
def test_nearby_write_permission_cannot_substitute(tmp_path, scope):
    policy = ADMIT + f'when action == "write" and target == "{scope}" => ALLOW\n' + DENY
    run_both(
        tmp_path,
        *compile_program(tmp_path, IMPORT + f'log.info("{SECRET}")\n', policy),
        code=2,
        output="",
        error="governance denied",
    )


def test_empty_message_uses_method_with_no_delimiter(tmp_path):
    policy = (
        ADMIT
        + 'when action == "write" and target == "thirst::log.debug" => ALLOW\n'
        + DENY
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, IMPORT + 'log.debug("")\n', policy),
        output="[DEBUG] \n",
    )


def test_import_is_mandatory(tmp_path):
    run_both(
        tmp_path,
        *compile_program(tmp_path, IMPORT + 'log.info("no")\n', LOG + DENY),
        code=2,
        output="",
        error="governance denied",
    )


@pytest.mark.parametrize("method", ["info", "warn", "error", "debug"])
def test_canonical_broker_record(method):
    msg = "é:water\n💧"
    record = "[" + method.upper() + "] " + msg
    policy = ADMIT + LOG + DENY
    for op in ("check-write", "write"):
        req = dict(envelope(policy, op), text=record, log=method)
        code, output, diagnostic = exchange(req)
        assert code == 0 and not diagnostic
        assert output == ((record + "\n").encode() if op == "write" else b"")
        assert exchange(req, private_json=True)[:2] == (1, b"")
        for fields in (
            {"target": "stdout"},
            {"log": "alert"},
            {"log": True},
            {"log": None},
            {"text": msg},
            {"text": "[INFO] " + msg, "log": "debug"},
            {"text": 42},
            {"log": method.upper()},
            {"log": method + "."},
        ):
            code, output, diag = exchange({**req, **fields})
            assert (code, output) == (1, b"")
            assert msg not in diag
        for p in (ADMIT + PRINT + DENY, LOG + DENY):
            code, output, diag = exchange(dict(req, policy=p))
            assert (code, output) == (2, b"")
            assert msg not in diag


def test_log_does_not_use_a_privileged_stdout_envelope():
    req = dict(envelope(ADMIT + LOG + DENY, "write"), text="[INFO] hi")
    assert exchange(req)[:2] == (2, b"")
    for op in ["bind", "import", "source-import", "check-read-stdin"]:
        bad = dict(envelope("when true => ALLOW", op), log="info", text="[INFO] hi")
        assert exchange(bad)[:2] == (1, b"")


def test_declared_bound_controls_exact_record_and_redacts_failure(tmp_path):
    src = (
        IMPORT
        + """glass announce(callback) effects [write "thirst::log.info:accepted"] {
    callback("accepted")
    callback("private:sentinel-239")
}
announce(log.info)
"""
    )
    source, artifact, rules = compile_program(tmp_path, src, ADMIT + LOG + DENY)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            rules,
            "--authority",
            "ops",
            code=2,
            output="[INFO] accepted\n",
            error="governance denied",
        )
        assert SECRET not in result.stderr


def test_prefix_newline_and_unicode_share_budget_with_stdout(tmp_path):
    src = (
        IMPORT + 'pour "start"\nspillage { log.error("💧") } error { pour "caught" }\n'
    )
    source, artifact, rules = compile_program(tmp_path, src, ADMIT + LOG + PRINT + DENY)
    expected = "start\n[ERROR] 💧\n"
    units = len(expected.encode("utf8"))
    for cmd, entry in (("run", source), ("run-js", artifact)):
        args = (
            cmd,
            entry,
            "--policy",
            rules,
            "--authority",
            "ops",
            "--max-stdout-bytes",
        )
        launch(tmp_path, *args, units, output=expected)
        launch(
            tmp_path,
            *args,
            units - 1,
            output="start\n",
            code=1,
            error="stdout byte limit",
        )


def test_no_remaining_space_still_requires_permission(tmp_path):
    src = IMPORT + 'pour "a"\nlog.debug("' + SECRET + '")\n'
    source, artifact, rules = compile_program(tmp_path, src, ADMIT + PRINT + DENY)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            rules,
            "--authority",
            "ops",
            "--max-stdout-bytes",
            2,
            output="a\n",
            code=2,
            error="governance denied",
        )
        assert SECRET not in result.stderr


def test_pure_module_denial_is_private(tmp_path):
    src = "module example: pure\n" + IMPORT + 'log.info("' + SECRET + '")\n'
    source, artifact, rules = compile_program(tmp_path, src)
    for cmd, entry in (("run", source), ("run-js", artifact)):
        result = launch(
            tmp_path,
            cmd,
            entry,
            "--policy",
            rules,
            "--authority",
            "ops",
            output="",
            code=1,
            error="pure",
        )
        assert SECRET not in result.stderr


def test_shared_display_for_nontext_messages(tmp_path):
    src = IMPORT + """log.info([true, none, 1.5])
log.debug(log.warn)
drink loop = []
push(loop, loop)
log.warn(loop)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, src, ADMIT + LOG + DENY),
        output="[INFO] [True, None, 1.5]\n[DEBUG] <callable>\n[WARN] [[...]]\n",
    )


def test_one_flushed_receipt_for_each_log_on_both_hosts(tmp_path):
    guest = tmp_path / "app"
    guest.mkdir()
    src = IMPORT + f'log.info("{SECRET}")\nlog.warn("second")\n'
    source, artifact, rules = compile_program(guest, src, ADMIT + LOG + DENY)
    db = tmp_path / "operator.sqlite3"
    for cmd, entry in (("run", source), ("run-js", artifact)):
        launch(
            guest,
            cmd,
            entry,
            "--policy",
            rules,
            "--authority",
            "operator",
            "--audit-db",
            db,
            "--require-audit",
            output=f"[INFO] {SECRET}\n[WARN] second\n",
        )
    view = inspect(db)
    assert view["valid"]
    receipts = view["receipts"]
    assert len(receipts) == 4 and all(item["outcome"] == "flushed" for item in receipts)
    assert len({item["run_id"] for item in receipts}) == 2
    assert len({item["dispatch_id"] for item in receipts}) == 4
    with TarlAuditArchive(str(db), create=False, read_only=True) as archive:
        assert archive.verify_chain().valid
    assert SECRET not in json.dumps(view) and SECRET.encode() not in db.read_bytes()


def test_manual_example_uses_operation_specific_permission(tmp_path):
    docs = Path(__file__).resolve().parents[1] / "docs"
    samples = []
    for file, title, fence in (
        ("GENERAL_PURPOSE_LANGUAGE.md", "Governed logging", "~~~"),
        ("THIRSTY_LANG_UTF_101.md", "Write a governed log message", chr(96) * 3),
    ):
        section = (
            (docs / file).read_text(encoding="utf8").split("### " + title + "\n", 1)[1]
        )
        samples.append(section.split(fence + "thirsty\n", 1)[1].split(fence, 1)[0])
    assert samples[0] == samples[1]
    policy = (
        ADMIT
        + 'when action == "write" and target == "thirst::log.info:ready" => ALLOW\n'
        + DENY
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, samples[0], policy),
        output="[INFO] ready\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("phase", ["intent", "outcome"])
def test_required_log_receipt_failure(tmp_path, host, phase):
    guest = tmp_path / "program"
    guest.mkdir()
    source, artifact, rules = compile_program(
        guest,
        IMPORT + f'log.info("{SECRET}")\nlog.warn("second")\n',
        ADMIT + LOG + DENY,
    )
    db = tmp_path / "journal.sqlite3"
    TarlAuditArchive(str(db)).close()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER reject_record BEFORE INSERT ON stdout_events "
            f"WHEN NEW.phase = '{phase}' "
            "BEGIN SELECT RAISE(ABORT, 'journal unavailable'); END"
        )
    intent = phase == "intent"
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
        code=2 if intent else 1,
        output="" if intent else f"[INFO] {SECRET}\n",
    )
    assert SECRET not in result.stderr
    view = inspect(db)
    assert view["valid"]
    assert [r["outcome"] for r in view["receipts"]] == (
        [] if intent else ["unresolved"]
    )
    assert SECRET not in json.dumps(view) and SECRET.encode() not in db.read_bytes()
    with TarlAuditArchive(str(db), create=False, read_only=True) as archive:
        assert archive.verify_chain().valid


def test_wrong_arity_is_recoverable_and_does_not_write(tmp_path):
    program = IMPORT + """spillage { log.info() } error { pour "missing" }
spillage { log.warn("a", "b") } error { pour "extra" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program, ADMIT + PRINT + DENY),
        output="missing\nextra\n",
    )

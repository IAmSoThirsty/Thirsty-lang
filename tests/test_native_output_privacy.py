"""Keep denied native output out of diagnostics without changing write authority."""

import json
import subprocess
import sys

import pytest

from utf.thirsty_lang.interpreter import GovernanceViolation

from .test_execution_boundaries import governed, parse
from .test_js_source_modules import launch, write

WRITERS = (
    ("log", "info", "[INFO] "),
    ("log", "warn", "[WARN] "),
    ("log", "error", "[ERROR] "),
    ("log", "debug", "[DEBUG] "),
    ("test", "describe", "\n  "),
    ("test", "it", "    ✓ "),
)
MARKER = "private:run.551:💧"


def source(module, member, value=MARKER):
    return (
        f'import "thirst::{module}" as reports\n'
        f"drink printer = reports.{member}\n"
        f"printer({json.dumps(value, ensure_ascii=False)})\n"
    )


@pytest.mark.parametrize("module, member, prefix", WRITERS)
def test_only_the_method_is_visible_when_write_is_denied(
    module, member, prefix, capsys
):
    operation = f"thirst::{module}.{member}"
    policy = (
        'when action == "import" => ALLOW\n'
        f'when action == "write" and target == "{operation}" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW'
    )
    machine = governed(policy)
    with pytest.raises(GovernanceViolation) as raised:
        machine.interpret(parse(source(module, member)))
    error = raised.value
    assert error.name == f"write {operation}"
    assert error.proof is machine._last_proof and error.proof is not None
    assert "DENY" in str(error.proof.verdict)
    assert MARKER not in str(error) + repr(error) + error.reason
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("module, member, prefix", WRITERS)
def test_allowed_writes_still_match_the_exact_message(module, member, prefix, capsys):
    operation = f"thirst::{module}.{member}"
    machine = governed(
        'when action == "import" => ALLOW\n'
        f'when action == "write" and target == "{operation}:accepted" => ALLOW'
    )
    machine.interpret(parse(source(module, member, "accepted")))
    assert capsys.readouterr().out == prefix + "accepted\n"


@pytest.mark.parametrize("module,member", [("log", "warn"), ("test", "it")])
def test_denied_native_output_is_absent_from_cli_and_receipts(tmp_path, module, member):
    guest = tmp_path / "application"
    marker = "private-237:\nforged receipt"
    operation = f"thirst::{module}.{member}"
    src = write(
        guest / "main.thirsty",
        "module governed_output: governed\n" + source(module, member, marker),
    )
    rules = write(
        guest / "runtime.tarl", 'when action == "import" => ALLOW\nwhen true => DENY\n'
    )
    db = tmp_path / "archive.db"
    result = launch(
        guest,
        "run",
        src,
        "--policy",
        rules,
        "--authority",
        "operator",
        "--require-audit",
        "--audit-db",
        db,
        code=2,
        output="",
        error=f"governance denied: write {operation}",
    )
    assert "private-237" not in result.stderr and "forged receipt" not in result.stderr
    assert "proof: verdict=" in result.stderr
    assert b"private-237" not in db.read_bytes()
    receipts = subprocess.run(
        [
            sys.executable,
            "-IB",
            "-m",
            "utf.tarl.cli",
            "audit",
            "stdout",
            "--db",
            db,
            "--json",
        ],
        cwd=guest,
        capture_output=True,
        encoding="utf8",
        check=True,
        timeout=60,
    )
    report = json.loads(receipts.stdout)
    assert report["valid"] and not report["receipts"]


def test_pure_rejection_does_not_print_message(capsys):
    machine = governed()
    with pytest.raises(RuntimeError, match="pure") as raised:
        machine.interpret(parse("module quiet: pure\n" + source("log", "info")))
    assert MARKER not in str(raised.value)
    assert capsys.readouterr().out == ""


def test_literal_deny_rule_is_private_but_still_provable(capsys):
    message = "sensitive-operator-note"
    target = f"thirst::log.error:{message}"
    machine = governed(
        'when action == "import" => ALLOW\n'
        f'when action == "write" and target == "{target}" => DENY\n'
        'when action == "write" => ALLOW'
    )
    with pytest.raises(GovernanceViolation) as caught:
        machine.interpret(parse(source("log", "error", message)))
    error = caught.value
    assert message in error.proof.matched_condition
    assert error.proof is machine._last_proof
    assert message not in error.reason + error.name + str(error)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "operation",
    [
        "write thirst::log.info_extra",
        "write thirst::test.assert_eq",
        "read thirst::log.info",
        "write thirst::fs.write_file_atomic",
        "write stdout",
    ],
)
def test_unrelated_denial_details_are_preserved(operation):
    name = operation + ":task"
    exc = GovernanceViolation(name, "permission refused")
    assert exc.name == name and exc.reason == "permission refused"
    assert str(exc) == f"governance denied: {name}: permission refused"

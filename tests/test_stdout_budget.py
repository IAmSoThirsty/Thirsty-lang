"""Cumulative output limits on both installed execution hosts."""

import json
import shutil

import pytest

from utf.thirsty_lang.execution import ExecutionLimits, ExecutionStopped
from utf.thirsty_lang.interpreter import Interpreter

from .test_execution_limits import parse
from .test_js_source_modules import launch, write
from .test_stdout_receipts import inspect

ALLOW_STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"
LIMIT_ERROR = "stdout byte limit exceeded"


def prepare(root, host, source, policy):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node is required for portable stdout verification")
    entry = write(root / "budget.thirsty", source)
    rules = write(root / "budget.tarl", policy)
    if host == "run-js":
        launch(root, "build", entry, "--policy", rules)
        entry = entry.with_suffix(".js")
    return (host, entry, "--policy", rules, "--authority", "operator")


def test_stdout_limits_accept_zero_and_have_a_finite_default():
    assert ExecutionLimits().max_stdout_bytes == 1_048_576
    assert ExecutionLimits(max_stdout_bytes=0).max_stdout_bytes == 0
    assert ExecutionLimits(max_stdout_bytes=2**63 - 1).max_stdout_bytes == 2**63 - 1


@pytest.mark.parametrize("value", [-1, True, False, 5.0, "9", None, 2**63])
def test_stdout_limit_requires_exact_nonnegative_signed_int(value):
    with pytest.raises(ValueError, match="max_stdout_bytes"):
        ExecutionLimits(max_stdout_bytes=value)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_utf8_boundaries_and_fresh_quota_on_each_launch(tmp_path, host, monkeypatch):
    monkeypatch.setenv("THIRSTY_JS_MAX_STDOUT_BYTES", "404")
    args = prepare(
        tmp_path,
        host,
        'pour "é"\npour "💧"\npour ""\n',
        ALLOW_STDOUT + DENY,
    )
    # Three bytes, then five bytes, then a one-byte empty record.
    launch(tmp_path, *args, "--max-stdout-bytes", 9, output="é\n💧\n\n")
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        8,
        code=1,
        output="é\n💧\n",
        error=LIMIT_ERROR,
    )
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        7,
        code=1,
        output="é\n",
        error=LIMIT_ERROR,
    )
    launch(tmp_path, *args, "--max-stdout-bytes", 9, output="é\n💧\n\n")


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_default_limit_rejects_an_oversized_record_without_a_prefix(tmp_path, host):
    args = prepare(tmp_path, host, 'pour "💧" * 262144\n', ALLOW_STDOUT + DENY)
    launch(tmp_path, *args, code=1, output="", error=LIMIT_ERROR)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_shield_keeps_its_independent_stdout_control(tmp_path, host):
    args = prepare(
        tmp_path,
        host,
        'module status: governed\nshield { pour "ready" }\n',
        ALLOW_STDOUT + DENY,
    )
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        0,
        code=1,
        output="",
        error="a non-shield module",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_exhaustion_prevents_pour_evaluation_and_guest_handlers(tmp_path, host):
    policy = (
        ALLOW_STDOUT
        + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
        + 'when action == "write" and target == "thirst::fs.write_file_atomic:argument.txt" => ALLOW\n'
        + 'when action == "write" and target == "thirst::fs.write_file_atomic:handler.txt" => ALLOW\n'
        + 'when action == "write" and target == "thirst::fs.write_file_atomic:later.txt" => ALLOW\n'
        + DENY
    )
    args = prepare(
        tmp_path,
        host,
        """import "thirst::fs" as fs
glass value() {
    fs.write_file_atomic("argument.txt", "argument ran")
    return "argument"
}
spillage { pour value() }
error { fs.write_file_atomic("handler.txt", "handler ran") }
fs.write_file_atomic("later.txt", "continued")
""",
        policy,
    )
    launch(
        tmp_path, *args, "--max-stdout-bytes", 0, code=1, output="", error=LIMIT_ERROR
    )
    assert not list(tmp_path.glob("*.txt"))


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_imported_call_cannot_get_fresh_quota(tmp_path, host):
    worker = write(tmp_path / "worker.thirsty", 'glass emit() { pour "é" }\n')
    import_rule = (
        f'when action == "import" and target == {json.dumps(str(worker))} => ALLOW\n'
    )
    args = prepare(
        tmp_path,
        host,
        'import "worker.thirsty" as worker\npour "x"\nworker.emit()\npour "after"\n',
        ALLOW_STDOUT + import_rule + DENY,
    )
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        4,
        code=1,
        output="x\n",
        error=LIMIT_ERROR,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_oversized_record_never_receives_a_flushed_receipt(tmp_path, host):
    args = prepare(
        tmp_path / "guest", host, 'pour "abc"\npour "hidden"\n', ALLOW_STDOUT + DENY
    )
    db = tmp_path / "audit.sqlite3"
    launch(
        tmp_path / "guest",
        *args,
        "--max-stdout-bytes",
        5,
        "--audit-db",
        db,
        "--require-audit",
        code=1,
        output="abc\n",
        error=LIMIT_ERROR,
    )
    report = inspect(db)
    assert report["valid"]
    outcomes = [receipt["outcome"] for receipt in report["receipts"]]
    assert outcomes.count("flushed") == 1
    assert set(outcomes) <= {"flushed", "not_dispatched"}


def test_reference_zero_limit_stays_joined_after_definer_returns(capsys):
    with (
        Interpreter(allow_ungoverned=True) as caller,
        Interpreter(
            allow_ungoverned=True,
            execution_limits=ExecutionLimits(max_stdout_bytes=0),
        ) as definer,
    ):
        callee = definer.interpret(parse("glass quiet() { return 1 }\nquiet"))
        caller.env.define("quiet", callee)
        with pytest.raises(ExecutionStopped, match=LIMIT_ERROR):
            caller.interpret(parse('quiet()\npour "unexpected"'))
        assert capsys.readouterr().out == ""
        caller.interpret(parse('print("a", "b")'))
        assert capsys.readouterr().out == "a b\n"


def test_reference_tighter_limit_accounts_for_already_written_bytes(capsys):
    with (
        Interpreter(allow_ungoverned=True) as caller,
        Interpreter(
            allow_ungoverned=True, execution_limits=ExecutionLimits(max_stdout_bytes=1)
        ) as definer,
    ):
        callee = definer.interpret(parse("glass quiet() { return 1 }\nquiet"))
        caller.env.define("quiet", callee)
        with pytest.raises(ExecutionStopped, match=LIMIT_ERROR):
            caller.interpret(parse('pour "a"\nquiet()'))
        assert capsys.readouterr().out == "a\n"

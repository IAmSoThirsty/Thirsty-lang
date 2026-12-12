"""Reference and Node contracts for host-limited exact integer arithmetic."""

import shutil
import subprocess

import pytest

from utf.thirsty_lang.execution import (
    INTEGER_BIT_LIMIT_ERROR,
    MAX_INTEGER_BITS,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    check_integer_arithmetic,
)

from .test_js_source_modules import launch, write

_STDOUT_POLICY = 'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'


_SQUARING_PROGRAM = "drink mut value: Int = 2\n" + "value = value * value\n" * 16


def run_hosts(root, program, *options, **expected):
    if shutil.which("node") is None:
        pytest.skip("Node is required for integer arithmetic limit parity")
    source = write(root / "integer-limit.thirsty", program)
    rules = write(root / "integer-limit.tarl", _STDOUT_POLICY)
    launch(root, "build", source, "--policy", rules)
    for command, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            root, command, artifact, "--policy", rules, "--authority", "integer-limit-test",
            "--timeout-seconds", "45", *options, **expected,
        )


def test_exact_arithmetic_at_the_width_limit(tmp_path):
    run_hosts(
        tmp_path,
        """drink value: Any = 11
pour value + 4
pour 3 * -5
pour -15 % 4
pour -8 / 8
pour 15 + 0.5
pour 0 * 15
pour 16 > 15
""",
        "--max-integer-bits", "4",
        output="15\n-15\n1\n-1.0\n15.5\n0\nTrue\n",
    )


def test_zero_bit_limit_permits_zero_and_preserves_float_arithmetic(tmp_path):
    run_hosts(
        tmp_path,
        "pour -0\npour 0 * 0\npour 1.5 + 1.5\n",
        "--max-integer-bits", "0",
        output="0\n0\n3.0\n",
    )


@pytest.mark.parametrize(
    ("expression", "bits"),
    [
        pytest.param("15 + 1", 4, id="sum-result"),
        pytest.param("-15 - 1", 4, id="negative-difference"),
        pytest.param("4 * 4", 4, id="product-lower-bound"),
        pytest.param("3 * 3", 3, id="product-exact-result"),
        pytest.param("16 / 16", 4, id="division-operands"),
        pytest.param("16 % 1", 4, id="remainder-operands"),
        pytest.param("-(16)", 4, id="unary-operand"),
        pytest.param("16 * 0.0", 4, id="mixed-operand"),
    ],
)
def test_arithmetic_limit_is_terminal_inside_guest_recovery(tmp_path, expression, bits):
    run_hosts(
        tmp_path,
        f'''spillage {{ pour {expression} }} error {{ pour "recovered" }}
pour "continued"
''',
        "--max-integer-bits", str(bits),
        code=1, output="", error=INTEGER_BIT_LIMIT_ERROR,
    )


def test_default_limit_stops_repeated_squaring(tmp_path, monkeypatch):
    # An externally set Node value must not override the verified launch defaults.
    monkeypatch.setenv("THIRSTY_JS_MAX_INTEGER_BITS", str(MAX_INTEGER_BITS))
    run_hosts(
        tmp_path, _SQUARING_PROGRAM + 'pour "escaped the default limit"\n',
        code=1, output="", error=INTEGER_BIT_LIMIT_ERROR,
    )


def test_standalone_javascript_runs_without_governed_arithmetic_limit(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is required for the standalone artifact")
    source = write(
        tmp_path / "standalone.thirsty", _SQUARING_PROGRAM,
    )
    launch(tmp_path, "build", source, "--allow-governance-loss")
    compiled = source.with_suffix(".js")
    assert "THIRSTY_JS_MAX_INTEGER_BITS" not in compiled.read_text(encoding="utf-8")
    result = subprocess.run(
        [node, compiled], cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=45,
    )
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize("value", [True, -1, MAX_INTEGER_BITS + 1, 3.0, "4"])
def test_execution_limit_rejects_invalid_integer_width(value):
    with pytest.raises(ValueError, match="max_integer_bits"):
        ExecutionLimits(max_integer_bits=value)


def test_reference_uses_tightest_joined_width_and_resets_between_runs():
    caller = ExecutionDomain(ExecutionLimits(max_integer_bits=8))
    callee = ExecutionDomain(ExecutionLimits(max_integer_bits=4))
    try:
        with pytest.raises(ExecutionStopped, match=INTEGER_BIT_LIMIT_ERROR):
            with caller.enter():
                check_integer_arithmetic(16)
                with callee.enter():
                    check_integer_arithmetic(-15)
                check_integer_arithmetic(16)
        with caller.enter():
            check_integer_arithmetic(16)
    finally:
        callee.close()
        caller.close()

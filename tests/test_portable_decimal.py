"""Exact Decimal values and portable rounding through both installed launchers."""

import json
import shutil
import sys
from decimal import Decimal, localcontext
from itertools import product

import pytest

from utf.thirsty_lang import cli, decimal_value

from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write

ROUNDINGS = {label: "ROUND_" + label.upper() for label in decimal_value.ROUNDINGS}


def cases():
    with localcontext() as context:
        context.prec = 256
        samples = ("0", "1", "-1", "2", "-2", "9.995", "-0.125", "9.99")
        for numerator, divisor, scale, rounding in product(
            samples, ("2", "-3", "0.05"), (0, 2, 7), ROUNDINGS
        ):
            unit = Decimal(1).scaleb(-scale)
            expected = (Decimal(numerator) / Decimal(divisor)).quantize(
                unit, rounding=ROUNDINGS[rounding]
            )
            if expected == 0:
                expected = expected.copy_abs()
            yield numerator, divisor, scale, rounding, format(expected, "f")


def test_reference_and_node_decimal_division_match_an_independent_oracle(tmp_path):
    inputs = list(cases())
    for first, second, places, mode, expected in inputs:
        computed = decimal_value.divide(
            decimal_value.parse(first), decimal_value.parse(second), places, mode
        )
        assert decimal_value.format_decimal(computed, places, "down") == expected
    run_node_probe(
        tmp_path,
        "const cases = " + json.dumps(inputs) + ";\n" + r"""
const assert = require('node:assert/strict');
const math = __decimalModule();
const parse = math.get('parse'), divide = math.get('divide'), format = math.get('format');
for (const [first, second, places, mode, expected] of cases) {
  assert.equal(format(divide(parse(first), parse(second), BigInt(places), mode), BigInt(places), 'down'),
               expected, [first, second, places, mode].join(' '));
}
assert.throws(() => __binary('+', parse('1'), 1n), /Expected a Decimal/);
assert.throws(() => __binary('/', parse('1'), parse('2')), /Use decimal.divide/);
assert.throws(() => parse('1\n'), /Invalid Decimal text/);
assert.throws(() => parse('1e-39'), /scale limit/);
assert.throws(() => __binary('*', parse('9e127'), parse('2')), /coefficient/);
assert.equal(__display(parse('+0003.000E+1')), '30');
assert.equal(__display(__binary('%', parse('-8.8'), parse('3'))), '-2.8');
assert.equal(__display(__neg(parse('0'))), '0');
assert.equal(__truth(parse('-0.00')), false);
assert.equal(__equal(parse('1.0'), parse('1')), true);
assert.equal(__equal(parse('1.0'), 1n), false);
assert.equal(__kind(parse('12')), 'decimal');
assert.equal(format(parse('9.995'), 2n, 'half_even'), '10.00');
assert.equal(format(parse('-1.225'), 2n, 'half_even'), '-1.22');
assert.equal(format(parse('-1.225'), 2n, 'half_up'), '-1.23');
assert.equal(format(parse('1e-38'), 38n, 'half_even'), '0.' + '0'.repeat(37) + '1');
assert.equal(math.get('to_int')(math.get('from_int')(10n ** 127n)), 10n ** 127n);
assert.throws(() => math.get('to_int')(parse('0.1')), /fractional part/);
""",
    )


@pytest.mark.parametrize(
    "value", [" 1", "1\n", "Infinity", "NaN", "١", ".1", "1.", "1e129", "1" * 257]
)
def test_invalid_decimal_text(value):
    with pytest.raises(ValueError):
        decimal_value.parse(value)


def test_exact_rounding_remainder_and_bounds():
    parse = decimal_value.parse
    assert str(parse("+0003.000E+1")) == "30"
    assert str(parse("0.1") + parse("0.2")) == "0.3"
    assert str(parse("2.500") * parse("1.2")) == "3"
    assert str(parse("-8.8") % parse("3")) == "-2.8"
    assert str(parse("8.8") % parse("-3")) == "2.8"
    assert not parse("-0.000")
    assert parse("12") == parse("12.00")
    assert parse("12") != 12
    assert decimal_value.format_decimal(parse("9.995"), 2, "half_even") == "10.00"
    assert decimal_value.format_decimal(parse("-1.225"), 2, "half_even") == "-1.22"
    assert decimal_value.format_decimal(parse("-1.225"), 2, "half_up") == "-1.23"
    assert str(parse("1e-38")) == "0." + "0" * 37 + "1"
    assert decimal_value.to_int(decimal_value.from_int(10**127)) == 10**127
    with pytest.raises(ValueError, match="fractional part"):
        decimal_value.to_int(parse("0.1"))
    with pytest.raises(OverflowError):
        parse("1e-39")
    with pytest.raises(OverflowError):
        parse("9e127") * parse("2")
    with pytest.raises(ZeroDivisionError):
        decimal_value.divide(parse("1"), parse("0"), 2, "half_even")
    with pytest.raises(ValueError):
        decimal_value.quantize(parse("1"), True, "half_even")
    with pytest.raises(ValueError):
        decimal_value.quantize(parse("1"), 2, "unknown")
    with pytest.raises(TypeError):
        parse("0.1") + 0.2
    with pytest.raises(TypeError):
        parse("1") / parse("2")


@pytest.mark.parametrize(
    "source, expected",
    [
        ("drink x: Decimal = 1.0\n", "Decimal"),
        ('drink x: Decimal = "1"\n', "Decimal"),
        ('drink x: decimal = "1"\n', "Decimal"),
        (
            'import "thirst::decimal" as d\ndrink x: Decimal = d.parse("1")\npour x / x\n',
            "decimal.divide",
        ),
        (
            'import "thirst::decimal" as d\ndrink x: Decimal = d.parse("1")\npour x + 1\n',
            "Decimal",
        ),
    ],
)
def test_checker_requires_the_decimal_domain(source, expected):
    _, diagnostics, _ = cli._check_source(source)
    assert any(expected in diagnostic.message for diagnostic in diagnostics)


def test_installed_report_uses_exact_decimals_and_governed_file_output(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for Decimal parity")
    if sys.platform not in ("win32", "linux"):
        pytest.skip("Atomic file output is available on Windows and Linux")
    (tmp_path / "out").mkdir()
    helper = write(
        tmp_path / "totals.thirsty",
        'module totals: pure\nimport "thirst::decimal" as d\n'
        "glass total(unit: decimal, qty: Int) -> Decimal {\n"
        '    return unit * d.from_int(qty) + d.parse("0.02")\n}\n',
    )
    main = write(
        tmp_path / "report.thirsty",
        'import "thirst::decimal" as d\nimport "thirst::fs" as fs\n'
        'import "totals.thirsty" as totals\n'
        'drink values: Reservoir[DECIMAL] = [d.parse("0.1"), d.parse("0.2")]\n'
        "drink mut cost: decimal = values[0] + values[1]\n"
        "cost = totals.total(cost, 3)\n"
        'drink average: Decimal = d.divide(cost, d.from_int(8), 3, "half_even")\n'
        'drink report = d.format(cost, 2, "half_even") + "\\n" + d.format(average, 3, "half_even")\n'
        'fs.write_file_atomic("out/totals.txt", report)\n'
        'pour [cost, average, -cost, cost > average, d.parse("0.9200") == cost]\n',
    )
    allow = (
        'when action == "import" and target in ["thirst::decimal", "thirst::fs", '
        + json.dumps(str(helper.resolve()))
        + "] => ALLOW\n"
        'when action == "write" and target in ["thirst::fs.write_file_atomic:out/totals.txt", "stdout"] => ALLOW\n'
        "when true => DENY\n"
    )
    policy = write(tmp_path / "policy.tarl", allow)
    launch(tmp_path, "lock")
    options = ("--locked", "--policy", policy)
    launch(tmp_path, "build", main, *options)
    artifact = main.with_suffix(".js")
    target = tmp_path / "out" / "totals.txt"
    for host, entry, prefix in (
        ("run", main, "Lockfile verified. Content integrity checks enabled.\n"),
        ("run-js", artifact, ""),
    ):
        launch(
            tmp_path,
            host,
            entry,
            *options,
            "--authority",
            "reporter",
            output=prefix + "[0.92, 0.115, -0.92, True, True]\n",
        )
        assert target.read_bytes() == b"0.92\n0.115"

    target.write_text("previous", encoding="utf-8")
    policy.write_text(allow.replace('"thirst::decimal", ', ""), encoding="utf-8")
    launch(tmp_path, "build", main, *options)
    for host, entry in (("run", main), ("run-js", artifact)):
        result = launch(
            tmp_path,
            host,
            entry,
            *options,
            "--authority",
            "reporter",
            code=2,
            error="thirst::decimal" if host == "run" else "Governance denied",
        )
        assert "0.92" not in result.stdout
        assert target.read_bytes() == b"previous"


def test_decimal_contract_refuses_gradual_mismatch_at_bindings(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for Decimal parity")
    policy = write(tmp_path / "policy.tarl", "when true => ALLOW\n")
    program = write(
        tmp_path / "validation.thirsty",
        'import "thirst::decimal" as d\n'
        "glass erased(value) { return value }\n"
        "glass take(value: Decimal) -> Decimal { return value }\n"
        'glass wrong_result() -> Decimal { return erased("text") }\n'
        'drink mut amount: Decimal = d.parse("0.1")\n'
        "drink values: Reservoir[Decimal] = [amount]\n"
        'spillage { amount = erased(2.0) } error { pour "assignment refused" }\n'
        'spillage { values[0] = erased(1) } error { pour "element refused" }\n'
        'spillage { take(erased(2)) } error { pour "argument refused" }\n'
        'spillage { wrong_result() } error { pour "return refused" }\n'
        "pour [amount, values[0]]\n",
    )
    launch(tmp_path, "build", program, "--policy", policy)
    for host, file in (("run", program), ("run-js", program.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            file,
            "--policy",
            policy,
            "--authority",
            "tester",
            output="assignment refused\nelement refused\nargument refused\nreturn refused\n[0.1, 0.1]\n",
        )

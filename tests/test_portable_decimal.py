"""Exact Decimal values and portable rounding through both installed launchers."""

import json
import shutil
import sys
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import product

import pytest

from utf.thirsty_lang import cli, decimal_value
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)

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
        "const cases = "
        + json.dumps(inputs)
        + ";\n"
        + r"""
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


def test_decimal_summaries_match_exact_rational_oracle(tmp_path):
    samples = (
        ("0.1", "0.20", "0.45"),
        ("-0.02", "-0.03"),
        ("0.02", "0.03"),
        ("1", "7", "2", "-3"),
        ("9e127", "-9e127", "1e-38"),
        ("0.00000000000000000000000000000000000001",),
    )
    cases = []
    with localcontext() as context:
        context.prec = 300
        for texts, places, mode in product(samples, (0, 2, 38), ROUNDINGS):
            values = tuple(map(decimal_value.parse, texts))
            fractions = sorted(Fraction(text) for text in texts)
            middle = len(fractions) // 2
            exact_mean = sum(fractions) / len(fractions)
            exact_median = fractions[middle]
            if len(fractions) % 2 == 0:
                exact_median = (fractions[middle - 1] + exact_median) / 2
            expected = []
            for operation, exact in (
                (decimal_value.mean, exact_mean),
                (decimal_value.median, exact_median),
            ):
                precise = Decimal(exact.numerator) / Decimal(exact.denominator)
                oracle = precise.quantize(
                    Decimal(1).scaleb(-places), rounding=ROUNDINGS[mode]
                )
                if not oracle:
                    oracle = oracle.copy_abs()
                rendered = format(oracle, "f")
                assert (
                    decimal_value.format_decimal(
                        operation(values, places, mode), places, "down"
                    )
                    == rendered
                )
                expected.append(rendered)
            cases.append([texts, places, mode, *expected])

    run_node_probe(
        tmp_path,
        "const cases = "
        + json.dumps(cases)
        + ";\n"
        + r"""
const assert = require('node:assert/strict');
const decimal = __decimalModule();
const parse = decimal.get('parse'), format = decimal.get('format');
for (const [texts, places, mode, mean, median] of cases) {
  const row = __immutable('tuple', texts.map(text => parse(text)));
  assert.equal(format(decimal.get('mean')(row, BigInt(places), mode), BigInt(places), 'down'), mean);
  assert.equal(format(decimal.get('median')(row, BigInt(places), mode), BigInt(places), 'down'), median);
}
""",
    )


def test_decimal_summary_amount_and_sample_boundaries(tmp_path):
    parse = decimal_value.parse
    samples = [
        parse("9e127"),
        parse("1e-38"),
        parse("9e127"),
        parse("-9e127"),
        parse("-9e127"),
    ]
    before = list(samples)
    assert decimal_value.sum_values(samples) == parse("1e-38")
    assert decimal_value.sum_values(list(reversed(samples))) == parse("1e-38")
    assert decimal_value.median(samples, 38, "down") == parse("1e-38")
    assert samples == before
    assert decimal_value.sum_values(()) == parse("0")
    assert decimal_value.sum_values([parse("1")] * 4_096) == parse("4096")
    with pytest.raises(OverflowError, match="coefficient or scale limit"):
        decimal_value.sum_values([parse("9e127")] * 2)
    assert decimal_value.mean([parse("9e127")] * 2, 38, "half_even") == parse("9e127")
    assert decimal_value.median([parse("9e127")] * 2, 38, "half_even") == parse("9e127")
    with pytest.raises(ValueError, match="sample count"):
        decimal_value.sum_values([parse("0")] * 4_097)
    for operation in (decimal_value.mean, decimal_value.median):
        with pytest.raises(ValueError, match="at least one"):
            operation([], 2, "half_even")
        with pytest.raises(TypeError, match="Expected a Decimal"):
            operation([parse("1"), False], 2, "half_even")
        with pytest.raises(ValueError, match="Decimal scale"):
            operation([parse("1")], True, "half_even")
        with pytest.raises(ValueError, match="Unknown Decimal rounding"):
            operation([parse("1")], 2, "unsupported")

    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const decimal = __decimalModule();
const parse = decimal.get('parse'), sum = decimal.get('sum');
const mean = decimal.get('mean'), median = decimal.get('median');
const texts = ['9e127', '1e-38', '9e127', '-9e127', '-9e127'];
const samples = texts.map(text => parse(text)), snapshot = samples.slice();
const small = __display(parse('1e-38'));
assert.equal(__display(sum(samples)), small);
assert.equal(__display(sum(samples.slice().reverse())), small);
assert.equal(__display(median(samples, 38n, 'down')), small);
assert.deepEqual(samples, snapshot);
assert.equal(__display(sum(__immutable('tuple', []))), '0');
assert.equal(__display(sum(Array(4096).fill(parse('1')))), '4096');
assert.throws(() => sum(Array(4097).fill(parse('0'))), /sample count/);
assert.throws(() => sum(__immutable('bytes', [1n])), /list or tuple/);
assert.throws(() => sum([parse('9e127'), parse('9e127')]), /coefficient or scale limit/);
for (const operation of [mean, median]) {
  assert.equal(__display(operation([parse('9e127'), parse('9e127')], 38n, 'half_even')),
               __display(parse('9e127')));
  assert.throws(() => operation([], 2n, 'half_even'), /at least one/);
  assert.throws(() => operation([parse('1'), 1n], 2n, 'half_even'), /Expected a Decimal/);
  assert.throws(() => operation([parse('1')], true, 'half_even'), /Decimal scale/);
  assert.throws(() => operation([parse('1')], 2n, 'unsupported'), /Unknown Decimal rounding/);
}
""",
    )


def test_decimal_median_charges_sort_to_the_active_budget(tmp_path, monkeypatch):
    values = [decimal_value.parse(str(index)) for index in (3, 1, 2, 0)]
    short = ExecutionDomain(ExecutionLimits(max_steps=8))
    exact = ExecutionDomain(ExecutionLimits(max_steps=13))
    try:
        with pytest.raises(ExecutionStopped, match="step limit exceeded"):
            with short.enter():
                decimal_value.median(values, 1, "half_even")
        with exact.enter():
            assert str(decimal_value.median(values, 1, "half_even")) == "1.5"
            assert exact.remaining_steps() == 0
    finally:
        short.close()
        exact.close()

    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "8")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const decimal = __decimalModule();
assert.throws(
  () => decimal.get('median')(['3', '1', '2', '0'].map(text => decimal.get('parse')(text)), 1n, 'half_even'),
  error => __isTerminal(error) && error.executionStop && /step limit exceeded at decimal median sort/.test(error.message),
);
""",
    )


def test_installed_decimal_summaries_respect_the_existing_import_policy(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for Decimal summary parity")
    source = write(
        tmp_path / "readings.thirsty",
        'import "thirst::decimal" as d\n'
        "glass summarize(values: Reservoir[Decimal]) -> String effects [] {\n"
        '    drink total = d.format(d.sum(values), 2, "half_even")\n'
        '    drink average = d.format(d.mean(values, 2, "half_even"), 2, "half_even")\n'
        '    drink middle = d.format(d.median(values, 2, "half_even"), 2, "half_even")\n'
        '    return total + "\\n" + average + "\\n" + middle\n'
        "}\n"
        'pour summarize([d.parse("0.2"), d.parse("0.1"), d.parse("0.6")])\n',
    )
    allow_write = 'when action == "write" and target == "stdout" => ALLOW\n'
    allow_import = 'when action == "import" and target == "thirst::decimal" => ALLOW\n'
    for admitted in (True, False):
        policy = write(
            tmp_path / "decimal.tarl",
            (allow_import if admitted else "") + allow_write + "when true => DENY\n",
        )
        launch(tmp_path, "build", source, "--policy", policy)
        for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                host,
                entry,
                "--policy",
                policy,
                "--authority",
                "reporter",
                code=0 if admitted else 2,
                output="0.90\n0.30\n0.20\n" if admitted else "",
                error=None if admitted else "thirst::decimal",
            )

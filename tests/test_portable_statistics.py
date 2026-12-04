"""Exact Decimal dispersion and its governed import boundary."""

import json
import shutil
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import product
from statistics import pvariance, variance

import pytest

from utf.thirsty_lang import decimal_statistics, decimal_value
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.js_statistics import RUNTIME

from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch, write


def test_dispersion_matches_independent_rational_and_decimal_oracles(tmp_path):
    offset = 10**120
    samples = (
        ("0", "0"),
        ("0.1", "0.20", "0.45"),
        ("-1", "0", "1", "5"),
        ("0", "1"),  # Population root exactly at the 0.5 rounding midpoint.
        ("0", "3"),  # Odd lower integer at the 1.5 midpoint.
        ("0", "5"),  # Even lower integer at the 2.5 midpoint.
        ("0", "2.99999999999999999999999999999999999999"),
        ("0", "3.00000000000000000000000000000000000001"),
        ("0", "1e-38", "2e-38"),
        (str(offset), str(offset + 1), str(offset + 4)),
    )
    operations = decimal_statistics.exports()
    cases = []
    with localcontext() as context:
        context.prec = 420
        for texts, places, mode in product(
            samples, (0, 2, 38), decimal_value.ROUNDINGS
        ):
            values = tuple(map(decimal_value.parse, texts))
            fractions = tuple(map(Fraction, texts))
            exact_population = pvariance(fractions)
            exact_sample = variance(fractions)
            expected = []
            for name, operation in operations.items():
                exact = exact_sample if name.startswith("sample_") else exact_population
                target = Decimal(exact.numerator) / Decimal(exact.denominator)
                if name.endswith("stddev"):
                    target = target.sqrt()
                result = target.quantize(
                    Decimal(1).scaleb(-places), rounding="ROUND_" + mode.upper()
                )
                reference = decimal_value.format_decimal(
                    operation(values, places, mode), places, "down"
                )
                assert reference == format(result, "f"), (name, texts, places, mode)
                expected.append([name, reference])
            cases.append([texts, places, mode, expected])

    run_node_probe(
        tmp_path,
        RUNTIME
        + "const cases = "
        + json.dumps(cases)
        + ";\n"
        + r"""
const assert = require('node:assert/strict');
const decimal = __decimalModule(), stats = __stdlib.get('thirst::statistics')();
for (const [texts, places, mode, expected] of cases) {
  const row = __immutable('tuple', texts.map(text => decimal.get('parse')(text)));
  for (const [name, result] of expected) {
    const actual = stats.get(name)(row, BigInt(places), mode);
    assert.equal(decimal.get('format')(actual, BigInt(places), 'down'), result,
      JSON.stringify({name, texts, places, mode}));
  }
}
""",
    )


def test_dispersion_validates_observations_and_bounds(tmp_path):
    parse = decimal_value.parse
    operations = decimal_statistics.exports()
    extent = [parse("-9e127"), parse("9e127")]
    for name, operation in operations.items():
        repeated = [parse("1.2")] * decimal_value.MAX_SAMPLES
        assert str(operation(repeated, 38, "up")) == "0"
        with pytest.raises(ValueError, match="at least one"):
            operation([], 0, "down")
        if name.startswith("sample_"):
            with pytest.raises(ValueError, match="at least two"):
                operation([parse("7")], 0, "down")
        else:
            assert str(operation([parse("7")], 38, "up")) == "0"
        with pytest.raises(ValueError, match="count exceeds"):
            operation(repeated + [parse("0")], 0, "down")
        with pytest.raises(TypeError, match="Decimal value"):
            operation([parse("1"), 2], 0, "down")
        with pytest.raises(TypeError, match="list or tuple"):
            operation("1.2", 0, "down")
        with pytest.raises(ValueError, match="scale"):
            operation(repeated, True, "up")
        with pytest.raises(ValueError, match="rounding mode"):
            operation(repeated, 38, "nearest")

    assert str(decimal_statistics.stddev(extent, 38, "up")) == "9" + "0" * 127
    for name in ("variance", "sample_variance", "sample_stddev"):
        with pytest.raises(OverflowError, match="coefficient"):
            operations[name](extent, 38, "up")

    run_node_probe(
        tmp_path,
        RUNTIME
        + r"""
const assert = require('node:assert/strict');
const parse = __decimalModule().get('parse'), stats = __stdlib.get('thirst::statistics')();
const repeated = Array(4096).fill(parse('1.2'));
for (const [name, operation] of stats) {
  assert.equal(__display(operation(repeated, 38n, 'up')), '0');
  assert.throws(() => operation([], 0n, 'down'), /at least one/);
  if (name.startsWith('sample_')) {
    assert.throws(() => operation([parse('7')], 0n, 'down'), /at least two/);
  } else {
    assert.equal(__display(operation([parse('7')], 38n, 'up')), '0');
  }
  assert.throws(() => operation([...repeated, parse('0')], 0n, 'down'), /count exceeds/);
  assert.throws(() => operation([parse('1'), 2n], 0n, 'down'), /Decimal value/);
  assert.throws(() => operation('1.2', 0n, 'down'), /list or tuple/);
  assert.throws(() => operation(repeated, true, 'up'), /scale/);
  assert.throws(() => operation(repeated, 38n, 'nearest'), /rounding mode/);
}
const extent = [parse('-9e127'), parse('9e127')];
assert.equal(__display(stats.get('stddev')(extent, 38n, 'up')), '9' + '0'.repeat(127));
for (const name of ['variance', 'sample_variance', 'sample_stddev']) {
  assert.throws(() => stats.get(name)(extent, 38n, 'up'), /coefficient/);
}
""",
    )


def test_statistics_charges_root_work_to_the_active_budget(tmp_path, monkeypatch):
    values = list(map(decimal_value.parse, ("-6", "6")))
    short = ExecutionDomain(ExecutionLimits(max_steps=6))
    exact = ExecutionDomain(ExecutionLimits(max_steps=7))
    try:
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            short.enter(),
        ):
            decimal_statistics.stddev(values, 0, "half_even")
        with exact.enter():
            assert str(decimal_statistics.stddev(values, 0, "half_even")) == "6"
            assert exact.remaining_steps() == 0
    finally:
        short.close()
        exact.close()

    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "6")
    run_node_probe(
        tmp_path,
        RUNTIME
        + r"""
const assert = require('node:assert/strict');
const parse = __decimalModule().get('parse');
assert.throws(
  () => __stdlib.get('thirst::statistics')().get('stddev')([parse('-6'), parse('6')], 0n, 'half_even'),
  error => __isTerminal(error) && error.executionStop && /step limit exceeded at statistics square root/.test(error.message),
);
""",
    )


def test_installed_locked_dependency_requires_statistics_import_authority(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for statistics host parity")
    helper = write(
        tmp_path / "summary.thirsty",
        """module summary: pure
import "thirst::statistics" as stats
glass summarize(values: Reservoir[Decimal]) -> Reservoir[Decimal] effects [] {
    return [stats.variance(values, 4, "half_even"), stats.sample_variance(values, 4, "half_even"),
            stats.stddev(values, 4, "half_even"), stats.sample_stddev(values, 4, "half_even")]
}
""",
    )
    main = write(
        tmp_path / "readings.thirsty",
        """import "thirst::decimal" as d
import "./summary.thirsty" as summary
drink values: Reservoir[Decimal] = [d.parse("2"), d.parse("4"), d.parse("4"), d.parse("4"),
                                    d.parse("5"), d.parse("5"), d.parse("7"), d.parse("9")]
pour summary.summarize(values)
""",
    )
    launch(tmp_path, "lock")
    for admitted in (True, False):
        imports = ["thirst::decimal", str(helper.resolve())]
        if admitted:
            imports.append("thirst::statistics")
        policy = write(
            tmp_path / "rules.tarl",
            f'when action == "import" and target in {json.dumps(imports)} => ALLOW\n'
            'when action == "write" and target == "stdout" => ALLOW\n'
            "when true => DENY\n",
        )
        options = ("--locked", "--policy", policy)
        launch(tmp_path, "build", main, *options)
        artifact = main.with_suffix(".js")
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
                "statistics-reader",
                output=prefix + ("[4, 4.5714, 2, 2.1381]\n" if admitted else ""),
                code=0 if admitted else 2,
                error=None if admitted else "thirst::statistics",
            )

"""Exact Decimal statistics for governed Node artifacts with a statistics import."""

import json

from utf.thirsty_lang.decimal_statistics import MODULE

RUNTIME = r"""
function __statisticsIntegerSqrt(value) {
  if (value === 0n) return 0n;
  let estimate = 1n << BigInt(Math.ceil(value.toString(2).length / 2));
  while (true) {
    __step('statistics square root');
    const lower = (estimate + value / estimate) / 2n;
    if (lower >= estimate) return estimate;
    estimate = lower;
  }
}
function __roundStatisticsRoot(numerator, denominator, scale, mode) {
  denominator *= __decimalPow(2 * (__decimalScale - scale));
  const floor = __statisticsIntegerSqrt(numerator / denominator);
  if (numerator === denominator * floor * floor) return floor;
  if (mode === 'up' || mode === 'ceiling') return floor + 1n;
  if (mode === 'half_up' || mode === 'half_even') {
    const midpointSquared = denominator * (2n * floor + 1n) ** 2n;
    const scaledNumerator = 4n * numerator;
    if (scaledNumerator > midpointSquared ||
        (scaledNumerator === midpointSquared && (mode === 'half_up' || floor % 2n === 1n))) {
      return floor + 1n;
    }
  }
  return floor;
}
function __decimalDispersion(values, places, mode, sample, deviation) {
  const scale = __checkedDecimalScale(places);
  if (!__decimalRoundings.includes(mode)) throw new Error('Unknown Decimal rounding mode');
  const coefficients = __decimalSampleCoefficients(values);
  const count = BigInt(coefficients.length);
  if (count === 0n) throw new RangeError('Decimal statistics require at least one observation');
  if (sample && count < 2n) throw new RangeError('Decimal sample statistics require at least two observations');

  let total = 0n, squares = 0n;
  for (const coefficient of coefficients) {
    __step('statistics sum of squares');
    total += coefficient;
    squares += coefficient * coefficient;
  }
  const numerator = count * squares - total * total;
  const denominator = count * (sample ? count - 1n : count);
  __step('statistics result');
  const rounded = deviation
    ? __roundStatisticsRoot(numerator, denominator, scale, mode)
    : __roundDecimalRatio(numerator, denominator, scale - 2 * __decimalScale, mode);
  return __makeDecimal(rounded, scale);
}
__stdlib.set(__STATISTICS_MODULE__, () => new Map([
  ['variance', __stdlibFunction((values, scale, mode) =>
    __decimalDispersion(values, scale, mode, false, false), 3)],
  ['sample_variance', __stdlibFunction((values, scale, mode) =>
    __decimalDispersion(values, scale, mode, true, false), 3)],
  ['stddev', __stdlibFunction((values, scale, mode) =>
    __decimalDispersion(values, scale, mode, false, true), 3)],
  ['sample_stddev', __stdlibFunction((values, scale, mode) =>
    __decimalDispersion(values, scale, mode, true, true), 3)],
]));
""".replace("__STATISTICS_MODULE__", json.dumps(MODULE))

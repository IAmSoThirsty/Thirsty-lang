"""Decimal primitives for verified Node artifacts."""

import json

from utf.thirsty_lang.decimal_value import (
    MAX_DIGITS,
    MAX_SAMPLES,
    MAX_SCALE,
    MAX_TEXT,
    ROUNDINGS,
)

_MODULE_PREFIX = (
    f"const __decimalDigits = {MAX_DIGITS}, __decimalScale = {MAX_SCALE}, "
    f"__decimalText = {MAX_TEXT}, __decimalMaxSamples = {MAX_SAMPLES};\n"
    f"const __decimalRoundings = {json.dumps(ROUNDINGS)};\n" + r"""
const __decimalValues = new WeakMap();
const __decimalBound = 10n ** BigInt(__decimalDigits);
function __decimalPow(scale) { return 10n ** BigInt(scale); }
function __makeDecimal(coefficient, scale) {
  if (coefficient === 0n) scale = 0;
  if (scale < 0) {
    coefficient *= __decimalPow(-scale);
    scale = 0;
  }
  while (scale && coefficient % 10n === 0n) {
    coefficient /= 10n;
    scale--;
  }
  if (coefficient <= -__decimalBound || coefficient >= __decimalBound || scale > __decimalScale) {
    throw new RangeError('Decimal exceeds its coefficient or scale limit');
  }
  const value = Object.freeze(Object.create(null));
  __decimalValues.set(value, {coefficient, scale});
  return value;
}
function __expectDecimal(value) {
  const decimal = __decimalValues.get(value);
  if (!decimal) throw new TypeError('Expected a Decimal value');
  return decimal;
}
function __decimalAbs(value) { return value < 0n ? -value : value; }
function __renderDecimal(coefficient, scale) {
  const sign = coefficient < 0n ? '-' : '';
  const digits = String(__decimalAbs(coefficient)).padStart(scale + 1, '0');
  return scale ? sign + digits.slice(0, -scale) + '.' + digits.slice(-scale) : sign + digits;
}
function __parseDecimal(text) {
  if (typeof text !== 'string' || text.length > __decimalText) {
    throw new TypeError('Expected bounded base-10 text');
  }
  const match = /^([+-]?)([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$/.exec(text);
  if (!match || match[0].length !== text.length) throw new Error('Invalid Decimal text');
  const [, sign, whole, fraction = '', exponent = '0'] = match;
  const shift = Number(exponent);
  if (!Number.isInteger(shift) || Math.abs(shift) > __decimalDigits) {
    throw new RangeError('Decimal exponent exceeds its limit');
  }
  return __makeDecimal(BigInt(sign + whole + fraction), fraction.length - shift);
}
function __decimalBinary(op, left, right) {
  const a = __expectDecimal(left), b = __expectDecimal(right);
  if (op === '/') throw new TypeError('Use decimal.divide with an explicit scale and rounding mode');
  if (op === '*') return __makeDecimal(a.coefficient * b.coefficient, a.scale + b.scale);
  const scale = Math.max(a.scale, b.scale);
  const x = a.coefficient * __decimalPow(scale - a.scale);
  const y = b.coefficient * __decimalPow(scale - b.scale);
  switch (op) {
    case '+': return __makeDecimal(x + y, scale);
    case '-': return __makeDecimal(x - y, scale);
    case '%':
      if (y === 0n) throw new RangeError('Decimal division by zero');
      return __makeDecimal(x % y, scale);
    case '<': return x < y;
    case '<=': return x <= y;
    case '>': return x > y;
    case '>=': return x >= y;
    default: throw new Error('Unsupported Decimal operator');
  }
}
function __checkedDecimalScale(value) {
  if (typeof value !== 'bigint' || value < 0n || value > BigInt(__decimalScale)) {
    throw new RangeError('Expected a Decimal scale from 0 to 38');
  }
  return Number(value);
}
function __roundDecimalRatio(numerator, denominator, shift, mode) {
  if (!__decimalRoundings.includes(mode)) throw new Error('Unknown Decimal rounding mode');
  if (denominator === 0n) throw new RangeError('Decimal division by zero');
  const negative = (numerator < 0n) !== (denominator < 0n);
  numerator = __decimalAbs(numerator);
  denominator = __decimalAbs(denominator);
  if (shift >= 0) numerator *= __decimalPow(shift);
  else denominator *= __decimalPow(-shift);
  let quotient = numerator / denominator;
  const remainder = numerator % denominator;
  if (remainder) {
    const twice = 2n * remainder;
    const increment = mode === 'up' || (mode === 'floor' && negative) ||
      (mode === 'ceiling' && !negative) || (mode === 'half_up' && twice >= denominator) ||
      (mode === 'half_even' && (twice > denominator || (twice === denominator && quotient % 2n === 1n)));
    if (increment) quotient++;
  }
  return negative ? -quotient : quotient;
}
function __quantizeDecimal(value, scale, rounding) {
  const input = __expectDecimal(value);
  return __makeDecimal(__roundDecimalRatio(input.coefficient, 1n, scale - input.scale, rounding), scale);
}
function __decimalSampleCoefficients(values) {
  const tuple = __immutableSequences.get(values);
  const items = tuple?.kind === 'tuple' ? tuple.items : values;
  if (!Array.isArray(items)) throw new TypeError('Expected a list or tuple of Decimal values');
  if (items.length > __decimalMaxSamples) throw new RangeError('Decimal sample count exceeds 4096');
  const coefficients = [];
  for (const item of items) {
    __step('decimal sample');
    const {coefficient, scale} = __expectDecimal(item);
    coefficients.push(coefficient * __decimalPow(__decimalScale - scale));
  }
  return coefficients;
}
function __sumDecimalCoefficients(coefficients) {
  return coefficients.reduce((total, coefficient) => total + coefficient, 0n);
}
function __meanDecimal(values, places, mode) {
  const scale = __checkedDecimalScale(places);
  const coefficients = __decimalSampleCoefficients(values);
  if (!coefficients.length) throw new RangeError('Decimal mean requires at least one sample');
  const total = __sumDecimalCoefficients(coefficients);
  return __makeDecimal(
    __roundDecimalRatio(total, BigInt(coefficients.length), scale - __decimalScale, mode), scale
  );
}
function __medianDecimal(values, places, mode) {
  const scale = __checkedDecimalScale(places);
  const coefficients = __decimalSampleCoefficients(values);
  const count = coefficients.length;
  if (!count) throw new RangeError('Decimal median requires at least one sample');
  // The reference host charges the same per-element merge passes.
  for (let width = 1; width < count; width *= 2) {
    for (let i = 0; i < count; i++) __step('decimal median sort');
  }
  coefficients.sort((a, b) => a < b ? -1 : a > b ? 1 : 0);
  __step('decimal median result');
  const middle = Math.floor(count / 2);
  let numerator = coefficients[middle], divisor = 1n;
  if (count % 2 === 0) {
    numerator += coefficients[middle - 1];
    divisor = 2n;
  }
  return __makeDecimal(__roundDecimalRatio(numerator, divisor, scale - __decimalScale, mode), scale);
}
function __decimalModule() {
  return new Map([
    ['parse', __stdlibFunction(__parseDecimal, 1)],
"""
)
_CONVERSIONS = r"""    ['from_int', __stdlibFunction(value => {
      if (typeof value !== 'bigint') throw new TypeError('Expected an Int');
      return __makeDecimal(value, 0);
    }, 1)],
    ['to_int', __stdlibFunction(value => {
      const decimal = __expectDecimal(value);
      if (decimal.scale) throw new Error('Decimal has a fractional part');
      return decimal.coefficient;
    }, 1)],
    ['divide', __stdlibFunction((left, right, places, rounding) => {
      const a = __expectDecimal(left), b = __expectDecimal(right);
      const scale = __checkedDecimalScale(places);
      return __makeDecimal(
        __roundDecimalRatio(a.coefficient, b.coefficient, scale + b.scale - a.scale, rounding), scale
      );
    }, 4)],
    ['quantize', __stdlibFunction((value, scale, rounding) =>
      __quantizeDecimal(value, __checkedDecimalScale(scale), rounding), 3)],
    ['format', __stdlibFunction((value, places, rounding) => {
      const scale = __checkedDecimalScale(places);
      const decimal = __expectDecimal(__quantizeDecimal(value, scale, rounding));
      return __renderDecimal(decimal.coefficient * __decimalPow(scale - decimal.scale), scale);
    }, 3)],
"""
_STATISTICS = r"""    ['sum', __stdlibFunction(values =>
      __makeDecimal(__sumDecimalCoefficients(__decimalSampleCoefficients(values)), __decimalScale), 1)],
    ['mean', __stdlibFunction(__meanDecimal, 3)],
    ['median', __stdlibFunction(__medianDecimal, 3)],
"""
_MODULE_END = """  ]);
}
"""

DECIMAL_RUNTIME = _MODULE_PREFIX + _CONVERSIONS + _STATISTICS + _MODULE_END
# The v1 signature covers the complete artifact, including export order.
SHIELD_V1_DECIMAL_RUNTIME = _MODULE_PREFIX + _STATISTICS + _CONVERSIONS + _MODULE_END

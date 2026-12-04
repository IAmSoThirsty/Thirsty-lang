"""Bounded immutable fixed-point arithmetic for Thirsty-Lang."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

MODULE = "thirst::decimal"
MAX_DIGITS = 128
MAX_SCALE = 38
MAX_TEXT = 256
ROUNDINGS = ("half_even", "half_up", "down", "up", "floor", "ceiling")
_LIMIT = 10**MAX_DIGITS
_NUMBER = re.compile(r"([+-]?)([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?")


@total_ordering
@dataclass(frozen=True, slots=True, repr=False)
class DecimalValue:
    """An exact coefficient times ten to the negative scale."""

    coefficient: int
    scale: int

    def __post_init__(self) -> None:
        if (
            type(self.coefficient) is not int
            or type(self.scale) is not int
            or not -_LIMIT < self.coefficient < _LIMIT
            or not 0 <= self.scale <= MAX_SCALE
            or (self.scale and self.coefficient % 10 == 0)
        ):
            raise ValueError("Invalid canonical Decimal")

    def __str__(self) -> str:
        return _render(self.coefficient, self.scale)

    __repr__ = __str__

    def __bool__(self) -> bool:
        return self.coefficient != 0

    def __neg__(self) -> DecimalValue:
        return DecimalValue(-self.coefficient, self.scale)

    def __lt__(self, other: object) -> bool:
        a, b, _ = _aligned(self, _expect(other))
        return a < b

    def __add__(self, other: object) -> DecimalValue:
        a, b, scale = _aligned(self, _expect(other))
        return _make(a + b, scale)

    def __sub__(self, other: object) -> DecimalValue:
        a, b, scale = _aligned(self, _expect(other))
        return _make(a - b, scale)

    def __mul__(self, other: object) -> DecimalValue:
        value = _expect(other)
        return _make(self.coefficient * value.coefficient, self.scale + value.scale)

    def __mod__(self, other: object) -> DecimalValue:
        a, b, scale = _aligned(self, _expect(other))
        if not b:
            raise ZeroDivisionError("Decimal division by zero")
        remainder = abs(a) % abs(b)
        return _make(-remainder if a < 0 else remainder, scale)

    def __truediv__(self, _other: object) -> DecimalValue:
        raise TypeError("Use decimal.divide with an explicit scale and rounding mode")


def _make(coefficient: int, scale: int) -> DecimalValue:
    if coefficient == 0:
        return DecimalValue(0, 0)
    if scale < 0:
        coefficient *= 10**-scale
        scale = 0
    while scale and coefficient % 10 == 0:
        coefficient //= 10
        scale -= 1
    if not -_LIMIT < coefficient < _LIMIT or scale > MAX_SCALE:
        raise OverflowError("Decimal exceeds its coefficient or scale limit")
    return DecimalValue(coefficient, scale)


def _expect(value: object) -> DecimalValue:
    if type(value) is not DecimalValue:
        raise TypeError("Expected a Decimal value")
    return value


def _render(coefficient: int, scale: int) -> str:
    digits = str(abs(coefficient))
    sign = "-" if coefficient < 0 else ""
    if not scale:
        return sign + digits
    digits = digits.zfill(scale + 1)
    return sign + digits[:-scale] + "." + digits[-scale:]


def _aligned(a: DecimalValue, b: DecimalValue) -> tuple[int, int, int]:
    scale = max(a.scale, b.scale)
    return (
        a.coefficient * 10 ** (scale - a.scale),
        b.coefficient * 10 ** (scale - b.scale),
        scale,
    )


def parse(text: str) -> DecimalValue:
    if type(text) is not str or len(text) > MAX_TEXT:
        raise ValueError("Expected bounded base-10 text")
    match = _NUMBER.fullmatch(text)
    if match is None:
        raise ValueError("Invalid Decimal text")
    sign, whole, fraction, exponent_text = match.groups()
    fraction = fraction or ""
    exponent = int(exponent_text or "0")
    if abs(exponent) > MAX_DIGITS:
        raise ValueError("Decimal exponent exceeds its limit")
    return _make(int(sign + whole + fraction), len(fraction) - exponent)


def from_int(value: int) -> DecimalValue:
    if type(value) is not int:
        raise TypeError("Expected an Int")
    return _make(value, 0)


def to_int(value: DecimalValue) -> int:
    value = _expect(value)
    if value.scale:
        raise ValueError("Decimal has a fractional part")
    return value.coefficient


def _scale(value: int) -> int:
    if type(value) is not int or not 0 <= value <= MAX_SCALE:
        raise ValueError("Expected a Decimal scale from 0 to 38")
    return value


def _round_ratio(numerator: int, denominator: int, shift: int, mode: str) -> int:
    if type(mode) is not str or mode not in ROUNDINGS:
        raise ValueError("Unknown Decimal rounding mode")
    if not denominator:
        raise ZeroDivisionError("Decimal division by zero")
    negative = (numerator < 0) != (denominator < 0)
    numerator, denominator = abs(numerator), abs(denominator)
    if shift >= 0:
        numerator *= 10**shift
    else:
        denominator *= 10**-shift
    quotient, remainder = divmod(numerator, denominator)
    if remainder:
        twice = 2 * remainder
        increment = (
            mode == "up"
            or (mode == "floor" and negative)
            or (mode == "ceiling" and not negative)
            or (mode == "half_up" and twice >= denominator)
            or (
                mode == "half_even"
                and (
                    twice > denominator or (twice == denominator and quotient % 2 == 1)
                )
            )
        )
        if increment:
            quotient += 1
    return -quotient if negative else quotient


def divide(a: DecimalValue, b: DecimalValue, scale: int, rounding: str) -> DecimalValue:
    a, b, scale = _expect(a), _expect(b), _scale(scale)
    return _make(
        _round_ratio(a.coefficient, b.coefficient, scale + b.scale - a.scale, rounding),
        scale,
    )


def quantize(value: DecimalValue, scale: int, rounding: str) -> DecimalValue:
    value, scale = _expect(value), _scale(scale)
    return _make(
        _round_ratio(value.coefficient, 1, scale - value.scale, rounding), scale
    )


def format_decimal(value: DecimalValue, scale: int, rounding: str) -> str:
    value = quantize(value, scale, rounding)
    return _render(value.coefficient * 10 ** (scale - value.scale), scale)


def exports() -> dict:
    return {
        "parse": parse,
        "from_int": from_int,
        "to_int": to_int,
        "divide": divide,
        "quantize": quantize,
        "format": format_decimal,
    }

"""Bounded exact measures of dispersion over collections of Decimal readings."""

from utf.thirsty_lang.decimal_value import (
    MAX_SCALE,
    ROUNDINGS,
    DecimalValue,
    _make,
    _round_ratio,
    _sample_coefficients,
    _scale,
)
from utf.thirsty_lang.execution import checkpoint_execution

MODULE = "thirst::statistics"


def _integer_sqrt(value: int) -> int:
    if value == 0:
        return 0
    estimate = 1 << ((value.bit_length() + 1) // 2)
    while True:
        checkpoint_execution(step=True)
        lower = (estimate + value // estimate) // 2
        if lower >= estimate:
            return estimate
        estimate = lower


def _round_root(numerator: int, denominator: int, scale: int, mode: str) -> int:
    # Scale the squared result first. The floor of its truncated integer
    # square root is also the floor of the exact scaled rational root.
    denominator *= 10 ** (2 * (MAX_SCALE - scale))
    floor = _integer_sqrt(numerator // denominator)
    if numerator == denominator * floor * floor:
        return floor
    if mode in ("up", "ceiling"):
        return floor + 1
    if mode in ("half_up", "half_even"):
        midpoint_squared = denominator * (2 * floor + 1) ** 2
        scaled_numerator = 4 * numerator
        if scaled_numerator > midpoint_squared or (
            scaled_numerator == midpoint_squared
            and (mode == "half_up" or floor % 2 == 1)
        ):
            return floor + 1
    return floor


def _dispersion(
    values: object, scale: int, rounding: str, *, sample: bool, deviation: bool
) -> DecimalValue:
    scale = _scale(scale)
    if type(rounding) is not str or rounding not in ROUNDINGS:
        raise ValueError("Unknown Decimal rounding mode")
    coefficients = _sample_coefficients(values)
    count = len(coefficients)
    if not count:
        raise ValueError("Decimal statistics require at least one observation")
    if sample and count < 2:
        raise ValueError("Decimal sample statistics require at least two observations")

    total = squares = 0
    for coefficient in coefficients:
        checkpoint_execution(step=True)
        total += coefficient
        squares += coefficient * coefficient
    # Corrected sum of squares expressed as one integer ratio, with an
    # additional factor of n in the denominator to keep the numerator integral.
    numerator = count * squares - total * total
    denominator = count * (count - 1 if sample else count)
    checkpoint_execution(step=True)
    rounded = (
        _round_root(numerator, denominator, scale, rounding)
        if deviation
        else _round_ratio(numerator, denominator, scale - 2 * MAX_SCALE, rounding)
    )
    return _make(rounded, scale)


def variance(values: object, scale: int, rounding: str) -> DecimalValue:
    """Return the population variance, rounded once."""
    return _dispersion(values, scale, rounding, sample=False, deviation=False)


def sample_variance(values: object, scale: int, rounding: str) -> DecimalValue:
    """Return sample variance with the n - 1 divisor, rounded once."""
    return _dispersion(values, scale, rounding, sample=True, deviation=False)


def stddev(values: object, scale: int, rounding: str) -> DecimalValue:
    """Return the square root of the exact population variance, rounded once."""
    return _dispersion(values, scale, rounding, sample=False, deviation=True)


def sample_stddev(values: object, scale: int, rounding: str) -> DecimalValue:
    """Return the square root of the exact sample variance, rounded once."""
    return _dispersion(values, scale, rounding, sample=True, deviation=True)


def exports() -> dict:
    return {
        "variance": variance,
        "sample_variance": sample_variance,
        "stddev": stddev,
        "sample_stddev": sample_stddev,
    }

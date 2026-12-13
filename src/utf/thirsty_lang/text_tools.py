"""Bounded operations on Unicode scalar strings."""

import unicodedata
from typing import Literal, cast

from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution

TEXT_MODULE = "thirst::text"
MAX_TEXT_BYTES = 1_048_576
MAX_PARTS = 65_536
_NormalizationForm = Literal["NFC", "NFD", "NFKC", "NFKD"]
NORMALIZATION_FORMS: tuple[_NormalizationForm, ...] = ("NFC", "NFD", "NFKC", "NFKD")
_MAX_NORMALIZATION_NONSTARTERS = 30
# Unicode 17.0 PropList.txt, White_Space (25 scalar values).
WHITE_SPACE = (
    "\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)

# The original builtin follows Python's whitespace split, including its four
# additional C0 separators. The text module's trim uses Unicode White_Space.
SPLIT_WHITESPACE = WHITE_SPACE + "\x1c\x1d\x1e\x1f"


def compare_text(left: str, right: str) -> int:
    """Compare Unicode code points with a checkpoint before each bounded block."""
    common = min(len(left), len(right))
    for start in range(0, common, 256):
        checkpoint_execution(step=True)
        end = min(start + 256, common)
        a, b = left[start:end], right[start:end]
        if a != b:
            return -1 if a < b else 1
    return (len(left) > len(right)) - (len(left) < len(right))


def _check_size(size: int) -> int:
    if size > MAX_TEXT_BYTES:
        raise ValueError("Text exceeds the UTF-8 byte limit")
    return size


def text_size(value: str) -> int:
    if type(value) is not str:
        raise TypeError("Expected a String")
    _check_size(len(value))
    try:
        return _check_size(len(value.encode("utf-8")))
    except UnicodeEncodeError as error:
        raise ValueError("Text contains an invalid Unicode scalar") from error


def utf16_units(value: str) -> int:
    """Count result units in a validated scalar string without encoding a copy."""
    if value.isascii():
        return len(value)
    return len(value) + sum(ord(char) > 0xFFFF for char in value)


def charge_text_output(units: int, scalars: int) -> None:
    """Reserve validated Unicode output before charging the output scan."""
    charge_sequence_result(units)
    for _ in range(0, scalars, 256):
        checkpoint_execution(step=True)


def _measure(value: str) -> tuple[int, int]:
    """Validate the operand and count portable result units without slicing."""
    size = text_size(value)
    for _ in range(0, len(value), 256):
        checkpoint_execution(step=True)
    return size, utf16_units(value)


def _split_count(value: str, separator: str, count: int) -> int:
    if not separator:
        raise ValueError("Expected a nonempty text separator")
    if type(count) is not int or not 0 <= count <= MAX_TEXT_BYTES:
        raise ValueError("Expected a text count from 0 to 1048576")
    matches = min(value.count(separator), count) if count else 0
    for _ in range(min(matches, MAX_PARTS - 1)):
        checkpoint_execution(step=True)
    if matches >= MAX_PARTS:
        raise ValueError("Text exceeds the part limit")
    return matches


def split(value: str, separator: str, count: int = MAX_TEXT_BYTES) -> list[str]:
    _, units = _measure(value)
    _, removed = _measure(separator)
    matches = _split_count(value, separator, count)
    charge_sequence_result(matches + 1 + units - removed * matches)
    return value.split(separator, matches)


def split_fields(value: str, separator: str | None = None) -> list[str]:
    """Builtin split folds whitespace runs only when no separator is supplied."""
    if separator is not None:
        return split(value, separator)
    _, units = _measure(value)
    fields = 0
    in_field = False
    for char in value:
        if char.isspace():
            # Every whitespace character recognized by str.split fits one unit.
            units -= 1
            in_field = False
        elif not in_field:
            if fields == MAX_PARTS:
                raise ValueError("Text exceeds the part limit")
            checkpoint_execution(step=True)
            fields += 1
            in_field = True
    charge_sequence_result(fields + units)
    return value.split()


def join(parts: list[str], separator: str) -> str:
    if type(parts) is not list:
        raise TypeError("Expected a list of Strings")
    # Keep the same operands through measurement and publication, even if a
    # different interpreter thread modifies an alias of the input reservoir.
    snapshot = parts[: MAX_PARTS + 1]
    if len(snapshot) > MAX_PARTS:
        raise ValueError("Text exceeds the part limit")
    size, units = _measure(separator)
    gaps = max(len(snapshot) - 1, 0)
    size = _check_size(size * gaps)
    units *= gaps
    for part in snapshot:
        checkpoint_execution(step=True)
        part_size, part_units = _measure(part)
        size = _check_size(size + part_size)
        units += part_units
    charge_sequence_result(units)
    return separator.join(snapshot)


def replace(
    value: str, needle: str, replacement: str, count: int = MAX_TEXT_BYTES
) -> str:
    size, units = _measure(value)
    before, removed = _measure(needle)
    after, added = _measure(replacement)
    matches = _split_count(value, needle, count)
    _check_size(size + matches * (after - before))
    charge_sequence_result(units + matches * (added - removed))
    return value.replace(needle, replacement, matches)


def find(value: str, needle: str) -> int:
    text_size(value)
    text_size(needle)
    return value.find(needle)


def starts_with(value: str, prefix: str) -> bool:
    text_size(value)
    text_size(prefix)
    return value.startswith(prefix)


def ends_with(value: str, suffix: str) -> bool:
    text_size(value)
    text_size(suffix)
    return value.endswith(suffix)


def trim(value: str) -> str:
    _, units = _measure(value)
    start, end = 0, len(value)
    while start < end and value[start] in WHITE_SPACE:
        start += 1
    while end > start and value[end - 1] in WHITE_SPACE:
        end -= 1
    # All Unicode White_Space scalars occupy one UTF-16 unit.
    charge_sequence_result(units - start - (len(value) - end))
    return value[start:end]


def normalize(value: str, form: str = "NFC") -> str:
    """Normalize text with a bounded canonical reordering window."""
    _measure(value)
    if type(form) is not str or form not in NORMALIZATION_FORMS:
        raise ValueError("Expected a Unicode normalization form (NFC, NFD, NFKC, NFKD)")
    if value.isascii():
        charge_text_output(len(value), len(value))
        return value

    decomposition: _NormalizationForm = "NFKD" if form in ("NFKC", "NFKD") else "NFD"
    nonstarters = 0
    # Check single-scalar decompositions before normalizing the whole string.
    # Bounding a combining run also bounds the work of canonical reordering.
    for scalar in value:
        for part in unicodedata.normalize(decomposition, scalar):
            if unicodedata.combining(part):
                nonstarters += 1
                if nonstarters > _MAX_NORMALIZATION_NONSTARTERS:
                    raise ValueError("Text exceeds the normalization nonstarter limit")
            else:
                nonstarters = 0

    # Only the complete normalization resolves compositions across code points.
    result = unicodedata.normalize(cast(_NormalizationForm, form), value)
    text_size(result)
    charge_text_output(utf16_units(result), len(result))
    return result

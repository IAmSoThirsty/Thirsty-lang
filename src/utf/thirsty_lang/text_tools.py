"""Bounded operations on Unicode scalar strings."""

import unicodedata
from typing import Literal, cast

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


def _split(value: str, separator: str, count: int) -> list[str]:
    if not separator:
        raise ValueError("Expected a nonempty text separator")
    if type(count) is not int or not 0 <= count <= MAX_TEXT_BYTES:
        raise ValueError("Expected a text count from 0 to 1048576")
    parts = value.split(separator, min(count, MAX_PARTS))
    if len(parts) > MAX_PARTS:
        raise ValueError("Text exceeds the part limit")
    return parts


def split(value: str, separator: str, count: int = MAX_TEXT_BYTES) -> list[str]:
    text_size(value)
    text_size(separator)
    return _split(value, separator, count)


def join(parts: list[str], separator: str) -> str:
    if type(parts) is not list:
        raise TypeError("Expected a list of Strings")
    if len(parts) > MAX_PARTS:
        raise ValueError("Text exceeds the part limit")
    size = _check_size(text_size(separator) * max(len(parts) - 1, 0))
    for part in parts:
        size = _check_size(size + text_size(part))
    return separator.join(parts)


def replace(
    value: str, needle: str, replacement: str, count: int = MAX_TEXT_BYTES
) -> str:
    size = text_size(value)
    before = text_size(needle)
    after = text_size(replacement)
    parts = _split(value, needle, count)
    _check_size(size + (len(parts) - 1) * (after - before))
    return replacement.join(parts)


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
    text_size(value)
    return value.strip(WHITE_SPACE)


def normalize(value: str, form: str = "NFC") -> str:
    """Normalize text with a bounded canonical reordering window."""
    text_size(value)
    if type(form) is not str or form not in NORMALIZATION_FORMS:
        raise ValueError("Expected a Unicode normalization form (NFC, NFD, NFKC, NFKD)")
    if value.isascii():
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

    result = unicodedata.normalize(cast(_NormalizationForm, form), value)
    text_size(result)
    return result

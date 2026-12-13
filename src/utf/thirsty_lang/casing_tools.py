"""Pinned Unicode casing with explicit locale profiles and bounded work."""

from bisect import bisect_right

from utf.thirsty_lang._casing_data import (
    ABOVE,
    CASE_IGNORABLE,
    CASED,
    LOWER,
    LOWER_RULES,
    NONSTARTER,
    PROPERTY_RANGES,
    SOFT_DOTTED,
    UPPER,
    UPPER_RULES,
)
from utf.thirsty_lang.execution import checkpoint_execution
from utf.thirsty_lang.text_tools import (
    MAX_TEXT_BYTES,
    charge_text_output,
    text_size,
    utf16_units,
)

MODULE = "thirst::casing"
LOWER_OP = "casing-lower"
UPPER_OP = "casing-upper"

LOCALES = ("und", "tr", "az", "lt")
_STARTS = tuple(start for start, _, _ in PROPERTY_RANGES)
_FOLLOWED_BY_CASED = 1
_MORE_ABOVE = 2
_BEFORE_DOT = 4
_FINAL_SIGMA = 8
_AFTER_I = 16
_AFTER_SOFT_DOTTED = 32
_CONTEXT_BITS = {
    "Final_Sigma": _FINAL_SIGMA,
    "More_Above": _MORE_ABOVE,
    "After_I": _AFTER_I,
    "After_Soft_Dotted": _AFTER_SOFT_DOTTED,
}


def _properties(code: int) -> int:
    index = bisect_right(_STARTS, code) - 1
    if index >= 0 and code < PROPERTY_RANGES[index][1]:
        return PROPERTY_RANGES[index][2]
    return 0


def _following_contexts(value: str) -> bytearray:
    """Describe the original string to the right of each lowercased scalar."""
    contexts = bytearray(len(value))
    case_context = 0
    accent_context = 0
    for offset, char in enumerate(reversed(value)):
        if offset % 256 == 0:
            checkpoint_execution(step=True)
        contexts[len(value) - offset - 1] = case_context | accent_context
        props = _properties(ord(char))
        if not props & CASE_IGNORABLE:
            case_context = _FOLLOWED_BY_CASED if props & CASED else 0
        if props & ABOVE:
            accent_context = _MORE_ABOVE | (_BEFORE_DOT if char == "\u0307" else 0)
        elif not props & NONSTARTER:
            accent_context = 0
    return contexts


def _matches(condition: str, contexts: int) -> bool:
    if condition == "Not_Before_Dot":
        return not contexts & _BEFORE_DOT
    return condition == "" or bool(contexts & _CONTEXT_BITS[condition])


def _convert(value: str, locale: str, *, lowering: bool) -> str:
    if type(value) is not str:
        raise TypeError("Expected a String")
    if type(locale) is not str:
        raise TypeError("Expected a String locale profile")
    if len(locale) > 3 or not locale.isascii() or locale.lower() not in LOCALES:
        raise ValueError("Expected a casing locale profile (und, tr, az, lt)")
    text_size(value)
    profile = locale.lower()
    defaults, rules = (LOWER, LOWER_RULES) if lowering else (UPPER, UPPER_RULES)
    following = _following_contexts(value) if lowering else bytearray()
    preceded_by_cased = False
    preceding = 0
    chunks: list[str] = []
    size = units = scalars = 0
    for index, char in enumerate(value):
        if index % 256 == 0:
            checkpoint_execution(step=True)
        scalar = ord(char)
        props = _properties(scalar)
        contexts = preceding | (following[index] if lowering else 0)
        if preceded_by_cased and not contexts & _FOLLOWED_BY_CASED:
            contexts |= _FINAL_SIGMA
        mapped = defaults.get(scalar, char)
        for language, condition, replacement in rules.get(scalar, ()):
            if language in ("", profile) and _matches(condition, contexts):
                mapped = replacement
                break
        size += len(mapped.encode("utf-8"))
        if size > MAX_TEXT_BYTES:
            raise ValueError("Text exceeds the UTF-8 byte limit")
        scalars += len(mapped)
        units += utf16_units(mapped)
        chunks.append(mapped)
        if not props & CASE_IGNORABLE:
            preceded_by_cased = bool(props & CASED)
        if props & ABOVE or not props & NONSTARTER:
            preceding = (_AFTER_I if char == "I" else 0) | (
                _AFTER_SOFT_DOTTED if props & SOFT_DOTTED else 0
            )
    charge_text_output(units, scalars)
    return "".join(chunks)


def lower(value: str, locale: str) -> str:
    """Convert to lowercase using the selected Unicode casing profile."""
    return _convert(value, locale, lowering=True)


def upper(value: str, locale: str) -> str:
    """Convert to uppercase using the selected Unicode casing profile."""
    return _convert(value, locale, lowering=False)


def exports() -> dict:
    return {"lower": lower, "upper": upper}

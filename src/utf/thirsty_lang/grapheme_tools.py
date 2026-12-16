"""Unicode 17.0 default extended grapheme clusters, without normalization."""

from bisect import bisect_right
from collections.abc import Iterator

from utf.thirsty_lang._grapheme_data import (
    EXTENDED_PICTOGRAPHIC,
    GRAPHEME_BREAK,
    INDIC_CONJUNCT_BREAK,
)
from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution
from utf.thirsty_lang.text_tools import MAX_PARTS, text_size
from utf.thirsty_lang.typesys import FunctionType, IntType, ReservoirType, StringType

MODULE = "thirst::grapheme"
SPLIT_OP = "grapheme-split"
COUNT_OP = "grapheme-count"
SLICE_OP = "grapheme-slice"


def signature(name: str) -> FunctionType:
    """Keep checked calls and first-class function contracts in agreement."""
    if name == "split":
        return FunctionType(
            [StringType()], ReservoirType(StringType()), effects=frozenset()
        )
    if name == "count":
        return FunctionType([StringType()], IntType(), effects=frozenset())
    if name == "slice":
        return FunctionType(
            [StringType(), IntType(), IntType()], StringType(), effects=frozenset()
        )
    raise KeyError(name)


_GCB_STARTS = tuple(start for start, _, _ in GRAPHEME_BREAK)
_INDIC_STARTS = tuple(start for start, _, _ in INDIC_CONJUNCT_BREAK)
_EMOJI_STARTS = tuple(start for start, _ in EXTENDED_PICTOGRAPHIC)
_CONTROLS = frozenset({"Control", "CR", "LF"})


def _property(
    scalar: int,
    starts: tuple[int, ...],
    ranges: tuple[tuple[int, int, str], ...],
    default: str,
) -> str:
    index = bisect_right(starts, scalar) - 1
    if index >= 0 and scalar < ranges[index][1]:
        return ranges[index][2]
    return default


def _break(
    previous: str,
    current: str,
    *,
    indic_linked: bool,
    emoji_joined: bool,
    regional_run: int,
) -> bool:
    # Unicode Standard Annex #29, revision 47, GB3 through GB999.
    if previous == "CR" and current == "LF":
        return False
    if previous in _CONTROLS or current in _CONTROLS:
        return True
    if previous == "L" and current in ("L", "V", "LV", "LVT"):
        return False
    if previous in ("LV", "V") and current in ("V", "T"):
        return False
    if previous in ("LVT", "T") and current == "T":
        return False
    if current in ("Extend", "ZWJ", "SpacingMark") or previous == "Prepend":
        return False
    if indic_linked or emoji_joined:
        return False
    if current == "Regional_Indicator" and regional_run % 2:
        return False
    return True


def _ends(value: str) -> Iterator[tuple[int, int]]:
    """Yield exclusive scalar and UTF-16 offsets at each cluster boundary."""
    text_size(value)
    if not value:
        return

    units = 0
    previous = "Other"
    regional_run = 0
    indic_base = False
    indic_linker = False
    pictographic_run = False
    pictographic_joiner = False
    for index, char in enumerate(value):
        if index % 256 == 0:
            checkpoint_execution(step=True)
        scalar = ord(char)
        current = _property(scalar, _GCB_STARTS, GRAPHEME_BREAK, "Other")
        indic = _property(scalar, _INDIC_STARTS, INDIC_CONJUNCT_BREAK, "None")
        emoji_zone = bisect_right(_EMOJI_STARTS, scalar) - 1
        pictographic = emoji_zone >= 0 and scalar < EXTENDED_PICTOGRAPHIC[emoji_zone][1]

        if index and _break(
            previous,
            current,
            indic_linked=indic == "Consonant" and indic_linker,
            emoji_joined=pictographic and pictographic_joiner,
            regional_run=regional_run,
        ):
            yield index, units

        units += 2 if scalar > 0xFFFF else 1
        if current == "Regional_Indicator":
            regional_run += 1
        else:
            regional_run = 0
        if indic in ("Extend", "Linker"):
            indic_linker = indic_linker or (indic_base and indic == "Linker")
        else:
            indic_base = indic == "Consonant"
            indic_linker = False
        pictographic_joiner = current == "ZWJ" and pictographic_run
        pictographic_run = pictographic or (current == "Extend" and pictographic_run)
        previous = current

    checkpoint_execution()
    yield len(value), units


def split(value: str) -> list[str]:
    """Return the original text split into Unicode extended grapheme clusters."""
    ends: list[int] = []
    units = 0
    for end, boundary_units in _ends(value):
        units = boundary_units
        if len(ends) == MAX_PARTS:
            raise ValueError("Text exceeds the grapheme part limit")
        ends.append(end)
    # Every scalar belongs to exactly one part. Check the complete result
    # before creating any guest-visible strings, even for a single cluster.
    charge_sequence_result(len(ends) + units)
    start = 0
    parts: list[str] = []
    for end in ends:
        parts.append(value[start:end])
        start = end
    return parts


def count(value: str) -> int:
    """Count extended grapheme clusters without collecting the split strings."""
    return sum(1 for _ in _ends(value))


def _slice_bounds(
    value: str, start: int, stop: int
) -> tuple[tuple[int, int], tuple[int, int]]:
    """Resolve the two boundaries with constant state and reserve before copying."""
    if type(start) is not int or type(stop) is not int:
        raise TypeError("Grapheme slice positions must be Int values")
    if start < 0 or stop < 0:
        total = count(value)
        if start < 0:
            start = max(0, total + start)
        if stop < 0:
            stop = max(0, total + stop)

    # Drain even for an empty range so input checks and step costs are invariant.
    first = last = (0, 0)
    for position, boundary in enumerate(_ends(value), 1):
        if position <= start:
            first = boundary
        if position <= stop:
            last = boundary
    if first > last:
        last = first
    charge_sequence_result(last[1] - first[1])
    return first, last


def slice_text(value: str, start: int, stop: int) -> str:
    """Select a half-open interval of whole extended grapheme clusters."""
    first, last = _slice_bounds(value, start, stop)
    return value[first[0] : last[0]]


def slice_offsets(value: str, start: int, stop: int) -> tuple[int, int]:
    """Give Node offsets into its original text without serializing a second copy."""
    first, last = _slice_bounds(value, start, stop)
    return first[1], last[1]

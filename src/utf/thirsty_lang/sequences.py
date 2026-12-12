"""Native guest sequence operations without coercion callbacks.

Only exact list, str, tuple, bytes, RangeValue and (for indexing) dict values are
accepted. Sequence indices and slice bounds require exact integers, excluding
booleans and objects implementing ``__index__``. Strings are indexed by Unicode
code point; no grapheme segmentation or text normalization occurs.

Dictionary operations retain native hashable-key semantics, including enum and
tuple keys, boolean/numeric key equality, and KeyError for missing entries.
Dictionary keys can invoke ``__hash__`` or ``__eq__``: those key objects remain
an embedding trust boundary. The no-coercion guarantee concerns sequence
containers, sequence indices, and slice bounds, not arbitrary dictionary keys.

List slicing makes a shallow copy: the outer list is independent and element
references remain shared. Tuples, strings, and bytes remain their original
immutable container type; a full slice may reuse the original object.
"""

import sys
from typing import TypeAlias, cast

from utf.thirsty_lang.mutable_contracts import checked_setitem
from utf.thirsty_lang.range_value import RangeValue

SequenceValue: TypeAlias = list[object] | str | tuple[object, ...] | bytes

RESERVOIR_MODULE = "thirst::reservoir"

MAX_SEQUENCE_RESULT_UNITS = 1_000_000
MAX_REPEATED_SEQUENCE_UNITS = MAX_SEQUENCE_RESULT_UNITS
MAX_COLLECTION_KEY_DEPTH = 64
MAX_COLLECTION_KEY_NODES = 100_000
COLLECTION_KEY_BYTES_PER_STEP = 256

__all__ = [
    "get_index",
    "set_index",
    "get_slice",
    "repeat_sequence",
    "check_sequence_concatenation",
]


def _sequence(obj: object) -> SequenceValue:
    kind = type(obj)
    # Identity checks also avoid invoking a custom metaclass's equality/hash
    # when an embedding passes an unsupported host object.
    if kind is list or kind is str or kind is tuple or kind is bytes:
        return cast(SequenceValue, obj)
    raise TypeError("cannot index: expected a native list, string, tuple, or bytes")


def _index(index: object, size: int) -> int:
    if type(index) is not int:
        raise TypeError("sequence index must be an Int (booleans are not indices)")
    position = cast(int, index)
    if position < 0:
        position += size
    if position < 0 or position >= size:
        # Do not stringify the index: formatting extremely large integers can
        # itself fail, replacing the required IndexError with another error.
        raise IndexError(f"index out of bounds: size is {size}")
    return position


def _bound(value: object, name: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int:
        raise TypeError(
            f"slice {name} must be an Int or none (booleans are not bounds)"
        )
    return cast(int, value)


def get_index(obj: object, index: object) -> object:
    """Read one native sequence element or dictionary entry.

    Negative sequence indices count from the end; out-of-range indices raise
    IndexError. Missing dictionary keys raise KeyError without conversion.
    """
    if type(obj) is dict:
        return cast(dict[object, object], obj)[index]
    if type(obj) is RangeValue:
        return obj.start + _index(index, obj.length) * obj.step
    sequence = _sequence(obj)
    return sequence[_index(index, len(sequence))]


def set_index(obj: object, index: object, value: object) -> None:
    """Replace a list element or insert/replace a dictionary entry in place.

    List assignment never grows the list and validates before mutation.
    Strings, tuples, and bytes do not support indexed assignment.
    """
    if type(obj) is dict:
        checked_setitem(obj, index, value)
        return
    if type(obj) is list:
        sequence = cast(list[object], obj)
        position = _index(index, len(sequence))
        checked_setitem(sequence, position, value)
        return
    raise TypeError(
        "cannot index-assign: only native lists and dictionaries are mutable"
    )


def get_slice(
    obj: object,
    start: object = None,
    stop: object = None,
    step: object = None,
) -> SequenceValue | RangeValue:
    """Slice a native sequence, retaining its type and clipping outlying bounds.

    Bounds are none or exact integers; negative steps reverse traversal and
    zero steps raise ValueError. Large integers are handled by native slicing
    without converting arbitrary host objects or allocating from bound sizes.
    """
    sequence = obj if type(obj) is RangeValue else _sequence(obj)
    first = _bound(start, "start")
    last = _bound(stop, "stop")
    stride = _bound(step, "step")
    if stride == 0:
        raise ValueError("slice step cannot be zero")
    selection = slice(first, last, stride)
    if isinstance(sequence, RangeValue):
        return sequence.sliced(selection)
    positions = range(*selection.indices(len(sequence)))
    units = len(positions)
    limit = MAX_SEQUENCE_RESULT_UNITS
    if units <= limit and isinstance(sequence, str) and not sequence.isascii():
        for index in positions:
            if ord(sequence[index]) > 0xFFFF:
                units += 1
                if units > limit:
                    break
    if units > limit:
        raise ValueError("Sequence slice resource limit exceeded")
    _reserve_result(units)
    return sequence[selection]


def _sequence_units(sequence: SequenceValue, limit: int) -> int:
    units = len(sequence)
    if units <= limit and isinstance(sequence, str) and not sequence.isascii():
        units += sum(ord(character) > 0xFFFF for character in sequence)
    return units


def _reserve_result(units: int) -> None:
    # Execution limits use the per-operation constants defined in this module.
    from utf.thirsty_lang.execution import charge_sequence_result

    charge_sequence_result(units)


def check_sequence_concatenation(left: SequenceValue, right: SequenceValue) -> None:
    """Check the combined result size before allocating a new native sequence."""
    limit = MAX_SEQUENCE_RESULT_UNITS
    left_units = _sequence_units(left, limit - len(right))
    right_units = _sequence_units(right, limit - left_units)
    if left_units + right_units > limit:
        raise ValueError("Sequence concatenation resource limit exceeded")
    _reserve_result(left_units + right_units)


def repeat_sequence(value: object, count: object) -> SequenceValue:
    """Repeat an exact native sequence within the portable allocation limit."""
    sequence = _sequence(value)
    if type(count) is not int:
        raise TypeError("Sequence repeat count must be Int")
    if not -sys.maxsize - 1 <= count <= sys.maxsize:
        raise OverflowError("Sequence repeat count exceeds the index-sized Int range")
    if count <= 0 or not sequence:
        return sequence[:0]

    limit = MAX_SEQUENCE_RESULT_UNITS // count
    units = _sequence_units(sequence, limit)
    if units > limit:
        raise ValueError("Sequence repeat resource limit exceeded")
    _reserve_result(units * count)
    return sequence * count

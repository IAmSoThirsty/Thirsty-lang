"""Replayable integer ranges with constant storage and exact bounds."""

from collections.abc import Iterator
from dataclasses import dataclass

RANGE_MODULE = "thirst::range"
RANGE_INTEGER_BITS = 4096


@dataclass(frozen=True, slots=True)
class RangeValue:
    start: int
    stop: int
    step: int = 1

    def __post_init__(self) -> None:
        values = (self.start, self.stop, self.step)
        if any(type(value) is not int for value in values):
            raise TypeError("Range requires Int bounds and step")
        if any(value.bit_length() > RANGE_INTEGER_BITS for value in values):
            raise ValueError("Range integer exceeds the 4096-bit limit")
        if self.step == 0:
            raise ValueError("Range step cannot be zero")

    @property
    def length(self) -> int:
        """Count terms without narrowing the result to a host-sized index."""
        distance = self.stop - self.start if self.step > 0 else self.start - self.stop
        return 0 if distance <= 0 else 1 + (distance - 1) // abs(self.step)

    def sliced(self, selection: slice) -> "RangeValue":
        """Map clipped positions to bounds without visiting the selected terms."""
        size = self.length
        first, last, stride = selection.indices(size)
        if first == 0 and last == size and stride == 1:
            return self

        def endpoint(position: int) -> int:
            # Keep an unaligned exclusive stop instead of rounding it past
            # the published integer bound at the end of a forward slice.
            if position == size:
                return self.stop
            return self.start + position * self.step

        return RangeValue(endpoint(first), endpoint(last), self.step * stride)

    def __contains__(self, item: object) -> bool:
        """Match integer equality without a linear search or a coercion hook."""
        if type(item) is int or type(item) is bool:
            value = int(item)
        elif type(item) is float and item.is_integer():
            value = int(item)
        else:
            return False
        if self.step > 0:
            if not self.start <= value < self.stop:
                return False
        elif not self.stop < value <= self.start:
            return False
        return (value - self.start) % self.step == 0

    def __iter__(self) -> Iterator[int]:
        return iter(range(self.start, self.stop, self.step))

    def __repr__(self) -> str:
        return f"Range(start={self.start}, stop={self.stop}, step={self.step})"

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

    def __iter__(self) -> Iterator[int]:
        return iter(range(self.start, self.stop, self.step))

    def __repr__(self) -> str:
        return f"Range(start={self.start}, stop={self.stop}, step={self.step})"

"""Intrinsic Result variants shared by reference execution and governance."""

from dataclasses import dataclass
from reprlib import recursive_repr
from typing import Any


@dataclass(frozen=True, slots=True)
class ResultValue:
    """The variant is immutable; its payload can retain mutable aliases."""

    is_ok: bool
    payload: Any

    @property
    def variant(self) -> str:
        return "ok" if self.is_ok else "err"

    def unwrap(self) -> Any:
        if not self.is_ok:
            raise ValueError("Cannot unwrap a failure as a success")
        return self.payload

    def unwrap_error(self) -> Any:
        if self.is_ok:
            raise ValueError("Cannot unwrap a success as a failure")
        return self.payload

    @recursive_repr()
    def __repr__(self) -> str:
        return f"result {self.variant}({self.payload!r})"

"""A lazy sequence defined by an initial state and a governed step function."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

UNFOLD_MODULE = "thirst::iter"
Step = Callable[[object], object]


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class UnfoldValue:
    _open: Callable[[], Iterator[object]]

    def __iter__(self) -> Iterator[object]:
        from utf.thirsty_lang.mutable_contracts import checked_unfold_item

        for item in self._open():
            checked_unfold_item(self, item)
            yield item

    def __repr__(self) -> str:
        return "Unfold()"


def unfold(
    initial: object,
    advance: Step,
    *,
    bind: Callable[[Step], Step] | None = None,
) -> UnfoldValue:
    if not callable(advance):
        raise TypeError("unfold requires a callable step")
    step = bind(advance) if bind is not None else advance

    def items() -> Iterator[object]:
        state = initial
        while True:
            result = step(state)
            if result is None:
                return
            if type(result) is not list or len(result) != 2:
                raise TypeError("unfold step must return [item, next_state] or none")
            item, state = result
            yield item

    return UnfoldValue(items)

"""A lazy sequence defined by an initial state and a governed step function."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial

UNFOLD_MODULE = "thirst::iter"
Step = Callable[[object], object]
CheckItem = Callable[[object], None]


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class UnfoldValue:
    _open: Callable[[CheckItem], Iterator[object]]

    def __iter__(self) -> Iterator[object]:
        from utf.thirsty_lang.mutable_contracts import checked_unfold_item

        return self._open(partial(checked_unfold_item, self))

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

    def items(check: CheckItem) -> Iterator[object]:
        state = initial
        while True:
            result = step(state)
            if result is None:
                return
            if type(result) is not list or len(result) != 2:
                raise TypeError("unfold step must return [item, next_state] or none")
            item, state = result
            check(item)
            yield item

    return UnfoldValue(items)

"""Replayable lazy operators with deterministic upstream cursor ownership."""

from collections.abc import Callable, Generator

from utf.thirsty_lang.execution import checkpoint_execution
from utf.thirsty_lang.generator_cursor import (
    GeneratorCursor,
    GeneratorState,
    managed_iteration,
)
from utf.thirsty_lang.unfold_value import UnfoldValue


def _stream(value: object) -> UnfoldValue:
    if type(value) is not UnfoldValue:
        raise TypeError("Expected an Unfold stream")
    return value


def _identity_bind(function: Callable) -> Callable:
    return function


def owned_stream(
    traverse: Callable[[GeneratorState], Generator[object, None, None]],
    bind: Callable | None,
) -> UnfoldValue:
    bind_function: Callable
    if bind is None:
        bind_function = _identity_bind
    else:
        bind_function = bind

    def open_cursor(check: Callable[[object], None]) -> GeneratorCursor:
        return GeneratorCursor(traverse, bind_function, check)

    return UnfoldValue(bind_function(open_cursor))


def take(value: object, count: int, *, bind: Callable | None = None) -> UnfoldValue:
    """Yield at most count items and close upstream without pulling another."""
    source = _stream(value)
    if type(count) is not int or count < 0:
        raise ValueError("Stream count must be a nonnegative Int")

    def traverse(_state: GeneratorState) -> Generator[object, None, None]:
        if count == 0:
            return
        with managed_iteration(source) as items:
            cursor = iter(items)
            for _ in range(count):
                try:
                    item = next(cursor)
                except StopIteration:
                    return
                checkpoint_execution(step=True)
                yield item

    return owned_stream(traverse, bind)


def map_items(
    value: object,
    transform: Callable[[object], object],
    *,
    bind: Callable | None = None,
    invoke: Callable | None = None,
) -> UnfoldValue:
    """Apply transform on demand."""
    source = _stream(value)
    if not callable(transform):
        raise TypeError("Stream map requires a callable")

    def traverse(_state: GeneratorState) -> Generator[object, None, None]:
        with managed_iteration(source) as items:
            for item in items:
                checkpoint_execution(step=True)
                yield transform(item) if invoke is None else invoke(transform, item)

    return owned_stream(traverse, bind)


def filter_items(
    value: object,
    predicate: Callable[[object], object],
    *,
    bind: Callable | None = None,
    invoke: Callable | None = None,
) -> UnfoldValue:
    """Select items lazily with a Boolean predicate."""
    source = _stream(value)
    if not callable(predicate):
        raise TypeError("Stream filter requires a callable")

    def traverse(_state: GeneratorState) -> Generator[object, None, None]:
        with managed_iteration(source) as items:
            for item in items:
                checkpoint_execution(step=True)
                selected = (
                    predicate(item) if invoke is None else invoke(predicate, item)
                )
                if type(selected) is not bool:
                    raise TypeError("Stream filter predicate must return Bool")
                if selected:
                    yield item

    return owned_stream(traverse, bind)

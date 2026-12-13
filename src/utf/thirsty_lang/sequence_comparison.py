"""Bounded guest comparisons for native ordered sequences."""

import operator
from collections.abc import Callable
from typing import Any

from utf.thirsty_lang.execution import checkpoint_execution
from utf.thirsty_lang.text_tools import compare_text

MAX_COMPARISON_DEPTH = 64
Relation = Callable[[Any, Any], bool]


def compare_values(left: Any, right: Any, relation: Relation) -> bool:
    """Use ordinary scalar rules and visit sequence pairs in lexical order."""
    kind = type(left)
    if kind is type(right):
        if kind is str:
            return relation(compare_text(left, right), 0)
        if kind is list or kind is tuple or kind is bytes:
            decision = _sequence_pair(left, right, relation, 0)
            return relation(0, 0) if decision is None else decision
    return relation(left, right)


def _sequence_pair(
    left: Any, right: Any, relation: Relation, depth: int
) -> bool | None:
    """None means equal so the enclosing sequence must continue comparing."""
    if left is right:
        return None
    if depth >= MAX_COMPARISON_DEPTH:
        raise ValueError("Sequence comparison nesting limit exceeded")
    equality = relation is operator.eq or relation is operator.ne
    if equality and len(left) != len(right):
        return relation is operator.ne
    for a, b in zip(left, right, strict=False):
        checkpoint_execution(step=True)
        kind = type(a)
        if kind is type(b):
            if kind is str:
                order = compare_text(a, b)
                if order:
                    return relation(order, 0)
                continue
            if kind is list or kind is tuple or kind is bytes:
                decision = _sequence_pair(a, b, relation, depth + 1)
                if decision is not None:
                    return decision
                continue
        # Preserve native nested equality, including Bool/Int equivalence.
        if a is b or a == b:
            continue
        return (relation is operator.ne) if equality else relation(a, b)
    if len(left) != len(right):
        return relation(len(left), len(right))
    return None


def stable_sort(
    items: list[Any], reverse: bool, key: Callable[[Any], Any] | None
) -> list[Any]:
    """Merge a private snapshot with the same comparison schedule as Node."""
    size = len(items)
    keys = items
    if key is not None:
        keys = []
        for value in items:
            checkpoint_execution(step=True)
            keys.append(key(value))
    if size < 2:
        return items

    buffer = [None] * size
    key_buffer = buffer if key is None else [None] * size
    width = 1
    while width < size:
        for start in range(0, size, width * 2):
            middle = min(start + width, size)
            end = min(middle + width, size)
            left, right = start, middle
            for target in range(start, end):
                checkpoint_execution(step=True)
                take_right = left == middle
                if not take_right and right < end:
                    checkpoint_execution(step=True)
                    a, b = (left, right) if reverse else (right, left)
                    take_right = compare_values(keys[a], keys[b], operator.lt)
                if take_right:
                    index = right
                    right += 1
                else:
                    index = left
                    left += 1
                buffer[target] = items[index]
                if key is not None:
                    key_buffer[target] = keys[index]
        items, buffer = buffer, items
        keys, key_buffer = key_buffer, keys
        width *= 2
    return items

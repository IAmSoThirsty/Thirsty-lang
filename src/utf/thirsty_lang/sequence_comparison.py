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

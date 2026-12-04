"""Exact effect declarations, kept separate from authority and policy."""

from __future__ import annotations

import json
from collections.abc import Iterable

Effect = tuple[str, str]
EffectBound = frozenset[Effect]
ACTIONS = frozenset({"import", "read", "write", "execute", "network"})
MAX_EFFECTS = 32
MAX_TARGET_BYTES = 4096


def checked_effects(entries: object) -> EffectBound | None:
    """Validate an AST clause or its private JSON representation."""
    if entries is None:
        return None
    if not isinstance(entries, (list, tuple)) or len(entries) > MAX_EFFECTS:
        raise ValueError(f"An effects clause accepts at most {MAX_EFFECTS} entries")
    allowed: set[Effect] = set()
    for entry in entries:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError("Expected an effect action and exact target")
        action, target = entry
        if type(action) is not str or action not in ACTIONS:
            raise ValueError("Unknown effect action")
        if (
            type(target) is not str
            or not target.strip()
            or len(target.encode("utf-8")) > MAX_TARGET_BYTES
            or any(ord(character) < 32 or ord(character) == 127 for character in target)
        ):
            raise ValueError("Expected a nonblank, bounded effect target")
        if (action, target) in allowed:
            raise ValueError("Duplicate effect declaration")
        allowed.add((action, target))
    return frozenset(allowed)


def intersect_effects(
    left: EffectBound | None, right: EffectBound | None
) -> EffectBound | None:
    if left is None:
        return right
    if right is None:
        return left
    return left & right


def format_effects(entries: Iterable[Effect] | None) -> str:
    if entries is None:
        return ""
    return (
        " effects ["
        + ", ".join(
            f"{action} {json.dumps(target, ensure_ascii=False)}"
            for action, target in entries
        )
        + "]"
    )

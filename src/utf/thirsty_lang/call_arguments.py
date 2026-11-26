"""Shared shape checking for named calls in the checker and reference runtime."""


def named_order(
    parameters: tuple[str, ...] | None, count: int, names: tuple[str, ...]
) -> list[int]:
    """Map parameter slots to supplied argument indices."""
    if parameters is None:
        raise TypeError("This callable does not support named arguments")
    if len(set(parameters)) != len(parameters):
        raise TypeError("Callable has duplicate parameter names")
    if count != len(parameters) or len(names) > count:
        raise TypeError(
            f"Argument count mismatch: expected {len(parameters)}, got {count}"
        )

    positional = count - len(names)
    slots = [*range(positional), *([-1] * len(names))]
    by_name = {name: index for index, name in enumerate(parameters)}
    for source, name in enumerate(names, positional):
        target = by_name.get(name)
        if target is None:
            raise TypeError(f"Unknown named argument '{name}'")
        if slots[target] != -1:
            raise TypeError(f"Multiple values for parameter '{name}'")
        slots[target] = source
    return slots

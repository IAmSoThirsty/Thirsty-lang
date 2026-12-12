"""Argument shape and effect-free default expressions shared across entry points."""

from dataclasses import fields, is_dataclass

from utf.thirsty_lang import ast

_DEFAULT_NODES = {
    ast.ArrayLiteral,
    ast.BinaryOp,
    ast.BoolLiteral,
    ast.CondenseExpr,
    ast.DictLiteral,
    ast.FloatLiteral,
    ast.Identifier,
    ast.IntLiteral,
    ast.MemberAccess,
    ast.NoneLiteral,
    ast.QuenchedLiteral,
    ast.ResultLiteral,
    ast.SliceExpr,
    ast.StringLiteral,
    ast.Subscript,
    ast.TypeTest,
    ast.UnaryOp,
}


def validate_defaults(
    defaults: tuple[ast.Expr, ...],
    parameter_count: int,
    *,
    unavailable: tuple[str, ...] = (),
) -> None:
    if len(defaults) > parameter_count:
        raise ValueError("Default count exceeds the parameter count")
    blocked = frozenset(unavailable)
    pending: list[tuple[object, int, frozenset[str]]] = [
        (default, 0, blocked) for default in defaults
    ]
    visited = 0
    while pending:
        node, depth, blocked = pending.pop()
        visited += 1
        if visited > 5000 or depth > 64:
            raise ValueError("Parameter default expression exceeds the analysis budget")
        if isinstance(node, ast.Identifier) and node.name in blocked:
            raise ValueError(
                "Receiver is unavailable to a constructor parameter default"
            )
        if (
            type(node) is ast.ReservoirComprehension
            or type(node) is ast.SetComprehension
            or type(node) is ast.DictComprehension
        ):
            inner = blocked
            for clause in ast.comprehension_clauses(node):
                pending.append((clause.iterable, depth + 1, inner))
                inner = inner.difference((clause.variable,))
                pending.append((clause.condition, depth + 1, inner))
            projections = (
                (node.projection,)
                if isinstance(node, (ast.ReservoirComprehension, ast.SetComprehension))
                else (node.key, node.value)
            )
            pending.extend((part, depth + 1, inner) for part in projections)
        elif is_dataclass(node):
            if type(node) not in _DEFAULT_NODES:
                raise ValueError(
                    "Parameter defaults must be data expressions without calls or assignments"
                )
            pending.extend(
                (getattr(node, field.name), depth + 1, blocked)
                for field in fields(node)
                if field.name != "span"
            )
        elif isinstance(node, (list, tuple)):
            if len(node) > 5000 - visited - len(pending):
                raise ValueError(
                    "Parameter default expression exceeds the analysis budget"
                )
            pending.extend((item, depth + 1, blocked) for item in node)


def argument_order(
    parameters: tuple[str, ...] | None,
    count: int,
    names: tuple[str, ...],
    required: int,
) -> list[int | None]:
    """Return source indices in parameter order. None identifies an omitted default."""
    if parameters is None:
        raise TypeError("This callable does not support named arguments")
    if len(set(parameters)) != len(parameters):
        raise TypeError("Callable has duplicate parameter names")
    if (
        not 0 <= required <= len(parameters)
        or count > len(parameters)
        or len(names) > count
    ):
        raise TypeError(
            f"Argument count mismatch: expected at most {len(parameters)}, got {count}"
        )

    positional = count - len(names)
    slots: list[int | None] = [
        index if index < positional else None for index in range(len(parameters))
    ]
    by_name = {name: index for index, name in enumerate(parameters)}
    for source, name in enumerate(names, positional):
        target = by_name.get(name)
        if target is None:
            raise TypeError(f"Unknown named argument '{name}'")
        if slots[target] is not None:
            raise TypeError(f"Multiple values for parameter '{name}'")
        slots[target] = source
    for index in range(required):
        if slots[index] is None:
            raise TypeError(f"Missing required argument '{parameters[index]}'")
    return slots

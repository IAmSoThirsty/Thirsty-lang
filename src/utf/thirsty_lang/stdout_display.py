"""Format one guest stdout record without expanding unbounded shared subtrees."""

from collections.abc import Callable, Iterator
from io import StringIO

from utf.thirsty_lang.module_system import _OrderedSet
from utf.thirsty_lang.result_value import ResultValue


def format_stdout(args: tuple[object, ...], check: Callable[[int], None]) -> str:
    """Check the live run while building. Publication still reserves atomically."""
    from utf.thirsty_lang.interpreter import StructInstance

    active: set[int] = set()
    output = StringIO()
    size = 1  # The final LF is part of every prospective record.
    check(size)

    def emit(text: str) -> None:
        nonlocal size
        size += len(text)
        check(size)
        if not text.isascii():
            size += len(text.encode("utf-8")) - len(text)
            check(size)
        output.write(text)

    def quoted(value: str | bytes) -> None:
        # Select the same delimiter as repr, including across chunk boundaries.
        binary = isinstance(value, bytes)
        check(size + len(value) + (3 if binary else 2))
        if len(value) <= 512:
            emit(repr(value))
            return
        if isinstance(value, bytes):
            single_only = b"'" in value and b'"' not in value
            emit("b")
        else:
            single_only = "'" in value and '"' not in value
        quote = '"' if single_only else "'"
        emit(quote)
        for offset in range(0, len(value), 512):
            part = value[offset : offset + 512]
            # repr on a slice may choose the other quote. In that case it
            # contains single quotes and no double quotes, or no quotes at all.
            rendered = repr(part)
            start = 1 if binary else 0
            body = rendered[start + 1 : -1]
            if rendered[start] != quote:
                body = body.replace(quote, "\\" + quote)
            emit(body)
        emit(quote)

    def visit(value: object, nested: bool) -> Iterator[object]:
        if type(value) is str:
            if nested:
                quoted(value)
            else:
                emit(value)
            return
        if type(value) is bytes:
            quoted(value)
            return
        if callable(value):
            emit("<callable>")
            return

        identity = id(value)
        if type(value) is StructInstance:
            name = value.declaration.name
            if identity in active:
                emit(name + "(...)")
                return
            active.add(identity)
            emit(name + "(")
            for index, (field, item) in enumerate(value.fields.items()):
                if index:
                    emit(", ")
                emit(field)
                emit("=")
                yield item
            emit(")")
        elif type(value) is ResultValue:
            if identity in active:
                emit("...")
                return
            active.add(identity)
            emit("result " + value.variant + "(")
            yield value.payload
            emit(")")
        elif type(value) is dict:
            if identity in active:
                emit("{...}")
                return
            active.add(identity)
            emit("{")
            for index, (key, item) in enumerate(value.items()):
                if index:
                    emit(", ")
                yield key
                emit(": ")
                yield item
            emit("}")
        elif type(value) is list or type(value) is tuple or type(value) is _OrderedSet:
            if type(value) is tuple:
                left, right = "(", ",)" if len(value) == 1 else ")"
            elif type(value) is _OrderedSet:
                left, right = "set([", "])"
            else:
                left, right = "[", "]"
            if identity in active:
                emit(left + "..." + (")" if type(value) is tuple else right))
                return
            active.add(identity)
            emit(left)
            for index, item in enumerate(value):
                if index:
                    emit(", ")
                yield item
            emit(right)
        else:
            emit(repr(value) if nested else str(value))
            return
        active.remove(identity)

    # A suspended parent retains only its iterator and active ancestry. A
    # completed child may appear again, and must be counted and printed again.
    for index, arg in enumerate(args):
        if index:
            emit(" ")
        stack = [visit(arg, False)]
        while stack:
            try:
                child = next(stack[-1])
            except StopIteration:
                stack.pop()
            else:
                stack.append(visit(child, True))
    output.write("\n")
    return output.getvalue()

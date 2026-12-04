"""Own a suspended body and distinguish ordinary exit from terminal abandonment."""

from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

from utf.thirsty_lang.execution import ExecutionError
from utf.thirsty_lang.unfold_value import UnfoldValue

_END = object()


class FinishTraversal(BaseException):
    """Close a traversal without entering guest exception handlers."""


@dataclass(slots=True)
class GeneratorState:
    closing: bool = False


class GeneratorCursor(Iterator[object]):
    def __init__(
        self,
        body: Callable[[GeneratorState], Generator[object, None, None]],
        bind: Callable,
        check: Callable[[object], None],
    ) -> None:
        self._state = GeneratorState()
        self._body = body(self._state)
        self._check = check
        self._closed = False
        self._pull = bind(partial(next, self._body, _END))
        self._finish = bind(self._finish_body)

    def __next__(self) -> object:
        if self._closed:
            raise StopIteration
        try:
            item = self._pull()
        except BaseException:
            self.abandon()
            raise
        if item is _END:
            self._closed = True
            raise StopIteration
        try:
            self._check(item)
        except Exception as error:
            from utf.thirsty_lang.interpreter import GovernanceViolation

            if isinstance(error, (GovernanceViolation, ExecutionError)):
                self.abandon()
            else:
                self.close()
            raise
        except BaseException:
            self.abandon()
            raise
        return item

    def _finish_body(self) -> None:
        self._state.closing = True
        try:
            self._body.throw(FinishTraversal())
        except (FinishTraversal, StopIteration):
            return
        raise ExecutionError("A generator cannot yield while closing")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._finish()
        finally:
            self._body.close()

    def abandon(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._body.close()


@contextmanager
def managed_iteration(iterable) -> Iterator[Iterable[object]]:
    if not isinstance(iterable, (UnfoldValue, GeneratorCursor)):
        yield iterable
        return
    cursor = iter(iterable)
    if not isinstance(cursor, GeneratorCursor):
        yield cursor
        return

    from utf.thirsty_lang.interpreter import (
        GovernanceViolation,
        ReturnException,
        _LoopTransfer,
    )

    terminal = (GovernanceViolation, ExecutionError)
    try:
        yield cursor
    except terminal:
        cursor.abandon()
        raise
    except (FinishTraversal, ReturnException, _LoopTransfer):
        cursor.close()
        raise
    except Exception:
        # IteratorClose preserves an ordinary consumer failure when disposal
        # also fails ordinarily. A terminal failure still takes precedence.
        try:
            cursor.close()
        except terminal:
            raise
        except Exception:
            pass
        raise
    except BaseException:
        cursor.abandon()
        raise
    else:
        cursor.close()

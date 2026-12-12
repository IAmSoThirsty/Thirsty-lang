"""Host-owned file I/O accounting across Node policy broker invocations."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from utf.thirsty_lang.execution import (
    FILE_INPUT_LIMIT_ERROR,
    FILE_OUTPUT_LIMIT_ERROR,
    ExecutionLimits,
)

BUDGET_ENV = "THIRSTY_JS_FILE_OUTPUT_BUDGET"
FILE_OUTPUT_STOP_STATUS = 76
FILE_INPUT_STOP_STATUS = 77


class NodeFileOutputBudgetError(RuntimeError):
    """Host-owned file output state is unavailable."""


class NodeFileOutputBudgetExceeded(NodeFileOutputBudgetError):
    """The execution has exceeded its file output allowance."""


class NodeFileInputBudgetError(RuntimeError):
    """Host-owned file input state is unavailable."""


class NodeFileInputBudgetExceeded(NodeFileInputBudgetError):
    """The execution has exceeded its file input allowance."""


@contextmanager
def file_output_budget(
    limit: int, *, input_limit: int = ExecutionLimits().max_file_input_bytes
) -> Iterator[Path]:
    """Keep the ledger alive for one verified Node process tree."""
    with TemporaryDirectory(prefix="thirsty-file-output-") as directory:
        path = Path(directory).resolve() / "budget.sqlite3"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(
                "CREATE TABLE budget (id INTEGER PRIMARY KEY CHECK (id = 1), "
                "remaining INTEGER NOT NULL CHECK "
                "(typeof(remaining) = 'integer' AND remaining >= -1), "
                "input_remaining INTEGER NOT NULL CHECK "
                "(typeof(input_remaining) = 'integer' AND input_remaining >= -1))"
            )
            connection.execute("INSERT INTO budget VALUES (1, ?, ?)", (limit, input_limit))
        yield path


def read_node_file_input(path: Path, read: Callable[[int], bytes], size: int) -> bytes:
    """Serialize the allowance check and debit across private broker processes."""
    if not path.is_absolute():
        raise NodeFileInputBudgetError("Node file input budget unavailable")
    try:
        with (
            closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as connection,
            connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT input_remaining FROM budget WHERE id = 1").fetchone()
            if row is None or type(row[0]) is not int or row[0] < -1:
                raise NodeFileInputBudgetError("Node file input budget unavailable")
            balance = row[0]
            if balance > 0:
                data = read(min(size, balance + 1))
                remaining = balance - len(data) if len(data) <= balance else -1
            else:
                data, remaining = b"", -1
            if remaining != balance:
                connection.execute(
                    "UPDATE budget SET input_remaining = ? WHERE id = 1", (remaining,)
                )
    except sqlite3.Error as error:
        raise NodeFileInputBudgetError("Node file input budget unavailable") from error
    if remaining < 0:
        raise NodeFileInputBudgetExceeded(f"execution stopped: {FILE_INPUT_LIMIT_ERROR}")
    return data


def reserve_file_output(path: Path, size: int) -> None:
    """Debit once, or persist a terminal refusal without creating a new ledger."""
    try:
        with (
            closing(
                sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
            ) as connection,
            connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT remaining FROM budget WHERE id = 1"
            ).fetchone()
            if row is None or type(row[0]) is not int or row[0] < -1:
                raise NodeFileOutputBudgetError("Node file output budget unavailable")
            balance = row[0]
            remaining = balance - size if size <= balance else -1
            if balance != remaining:
                connection.execute(
                    "UPDATE budget SET remaining = ? WHERE id = 1", (remaining,)
                )
    except (OSError, ValueError, sqlite3.Error) as error:
        raise NodeFileOutputBudgetError(
            "Node file output budget unavailable"
        ) from error
    if remaining < 0:
        raise NodeFileOutputBudgetExceeded(
            f"execution stopped: {FILE_OUTPUT_LIMIT_ERROR}"
        )

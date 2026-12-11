"""Host-owned file output accounting across Node policy broker invocations."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from utf.thirsty_lang.execution import FILE_OUTPUT_LIMIT_ERROR

BUDGET_ENV = "THIRSTY_JS_FILE_OUTPUT_BUDGET"
FILE_OUTPUT_STOP_STATUS = 76


class NodeFileOutputBudgetError(RuntimeError):
    """Host-owned file output state is unavailable."""


class NodeFileOutputBudgetExceeded(NodeFileOutputBudgetError):
    """The execution has exceeded its file output allowance."""


@contextmanager
def file_output_budget(limit: int) -> Iterator[Path]:
    """Keep the ledger alive for one verified Node process tree."""
    with TemporaryDirectory(prefix="thirsty-file-output-") as directory:
        path = Path(directory).resolve() / "budget.sqlite3"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(
                "CREATE TABLE budget (id INTEGER PRIMARY KEY CHECK (id = 1), "
                "remaining INTEGER NOT NULL CHECK "
                "(typeof(remaining) = 'integer' AND remaining >= -1))"
            )
            connection.execute("INSERT INTO budget VALUES (1, ?)", (limit,))
        yield path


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

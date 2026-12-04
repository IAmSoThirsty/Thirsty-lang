"""Bounded, read-only queries over detached SQLite database bytes."""

import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from math import isfinite

from utf.thirsty_lang.execution import ExecutionError, checkpoint_execution

MODULE = "thirst::sqlite"
MAX_DATABASE_BYTES = 1_048_576
MAX_SQL_BYTES = 16 * 1024
MAX_PARAMETERS = 64
MAX_PARAMETER_BYTES = 128 * 1024
MAX_RESULT_BYTES = 256 * 1024
MAX_ROWS = 1_024
MAX_COLUMNS = 32
MAX_SCHEMA_OBJECTS = 256
MAX_VM_STEPS = 200_000
_PROGRESS_INTERVAL = 1_000
_HEADER = b"SQLite format 3\x00"
_READ_FUNCTIONS = frozenset(
    "abs avg char coalesce concat concat_ws count format glob group_concat "
    "hex ifnull iif instr julianday length like likelihood likely lower "
    "ltrim max min nullif printf quote replace round rtrim sign soundex "
    "strftime substr substring sum time date datetime total trim typeof "
    "unicode unixepoch unlikely upper zeroblob json json_array json_extract "
    "json_object json_quote json_type json_valid json_array_length "
    "json_group_array json_group_object rank dense_rank row_number lag lead "
    "first_value last_value nth_value ntile percent_rank cume_dist".split()
)
_CLOCK_FUNCTIONS = frozenset(
    {"date", "datetime", "julianday", "strftime", "time", "unixepoch"}
)

SqlValue = int | float | str | bytes | None
SqlRows = list[dict[str, SqlValue]]


def authorizer(read_only: bool, *, snapshot_tables: frozenset[str] | None = None):
    """Permit the existing read-only SQL subset, with an optional snapshot inventory."""

    def authorize(action, arg1, arg2, database, trigger):
        if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            name = (arg2 or "").lower()
            if name == "load_extension" or (read_only and name not in _READ_FUNCTIONS):
                return sqlite3.SQLITE_DENY
            if snapshot_tables is not None and name in _CLOCK_FUNCTIONS:
                return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and snapshot_tables is not None:
            # SQLite supplies no schema for a read without a column, such as COUNT(*).
            main_read = database == "main" or (database is None and arg2 == "")
            if not main_read or arg1 not in snapshot_tables:
                return sqlite3.SQLITE_DENY
        if not read_only or action in (
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_READ,
            sqlite3.SQLITE_RECURSIVE,
            sqlite3.SQLITE_FUNCTION,
        ):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return authorize


def _validate_database(database: bytes) -> None:
    if type(database) is not bytes:
        raise TypeError("SQLite snapshot requires immutable bytes")
    if len(database) > MAX_DATABASE_BYTES:
        raise ValueError("SQLite snapshot exceeds the database byte limit")
    if len(database) < 100 or not database.startswith(_HEADER):
        raise ValueError("Expected a complete SQLite snapshot")
    if database[18:20] != b"\x01\x01":
        raise ValueError("SQLite snapshot requires standalone rollback format")
    page_size = int.from_bytes(database[16:18], "big")
    if page_size == 1:
        page_size = 65_536
    if (
        not 512 <= page_size <= 65_536
        or page_size & (page_size - 1)
        or len(database) % page_size
    ):
        raise ValueError("SQLite snapshot has an invalid page size or incomplete page")


def _value_size(value: object) -> int:
    if value is None:
        return 1
    if type(value) is int and -(2**63) <= value < 2**63:
        return 8
    if type(value) is float and isfinite(value):
        return 8
    if type(value) is bytes:
        return len(value)
    if type(value) is str:
        return len(value.encode("utf-8"))
    raise ValueError("SQLite snapshot requires finite scalar values or immutable bytes")


def _check_parameters(
    params: list[SqlValue] | tuple[SqlValue, ...] | dict[str, SqlValue],
) -> None:
    if (
        type(params) is not list
        and type(params) is not tuple
        and type(params) is not dict
    ):
        raise TypeError(
            "SQLite snapshot parameters require a sequence or string-keyed dictionary"
        )
    if len(params) > MAX_PARAMETERS:
        raise ValueError("SQLite snapshot exceeds the parameter limit")
    size = 0
    values: Iterable[SqlValue]
    if type(params) is dict:
        for key in params:
            if (
                type(key) is not str
                or not key
                or "\x00" in key
                or len(key) > MAX_SQL_BYTES
            ):
                raise ValueError("Invalid SQLite snapshot parameter name")
            size += len(key.encode("utf-8"))
        values = params.values()
    else:
        values = params
    for value in values:
        if type(value) is str and len(value) > MAX_PARAMETER_BYTES - size:
            raise ValueError("SQLite snapshot exceeds the parameter byte limit")
        size += _value_size(value)
        if size > MAX_PARAMETER_BYTES:
            raise ValueError("SQLite snapshot exceeds the parameter byte limit")
    if size > MAX_PARAMETER_BYTES:
        raise ValueError("SQLite snapshot exceeds the parameter byte limit")


def _snapshot_tables(conn: sqlite3.Connection) -> frozenset[str]:
    tables = set()
    with closing(conn.execute("PRAGMA main.table_list")) as inventory:
        if inventory.description is None:
            raise ValueError("SQLite snapshot table inventory is unavailable")
        for index, (schema, name, kind, *_details) in enumerate(inventory, 1):
            if index > MAX_SCHEMA_OBJECTS:
                raise ValueError("SQLite snapshot exceeds the schema object limit")
            if kind in {"virtual", "shadow"}:
                raise ValueError("SQLite snapshot refuses virtual and shadow tables")
            if schema == "main" and kind in {"table", "view"}:
                tables.add(name)
    return frozenset(tables)


def _collect_rows(cursor: sqlite3.Cursor) -> SqlRows:
    if cursor.description is None:
        raise ValueError("SQLite snapshot query must return rows")
    columns = [field[0] for field in cursor.description]
    if len(columns) > MAX_COLUMNS:
        raise ValueError("SQLite snapshot exceeds the result column limit")
    if any(not column for column in columns) or len(set(columns)) != len(columns):
        raise ValueError("SQLite snapshot requires unique nonempty result column names")
    name_bytes = sum(len(column.encode("utf-8")) + 1 for column in columns)
    size = name_bytes
    if size > MAX_RESULT_BYTES:
        raise ValueError("SQLite snapshot exceeds the result byte limit")
    rows: SqlRows = []
    for row in cursor:
        if len(rows) >= MAX_ROWS:
            raise ValueError("SQLite snapshot exceeds the result row limit")
        size += name_bytes + sum(_value_size(value) + 1 for value in row)
        if size > MAX_RESULT_BYTES:
            raise ValueError("SQLite snapshot exceeds the result byte limit")
        rows.append(dict(zip(columns, row, strict=True)))
    return rows


def query_snapshot(
    database: bytes,
    sql: str,
    params: list[SqlValue] | tuple[SqlValue, ...] | dict[str, SqlValue] = (),
) -> SqlRows:
    """Query one detached rollback-format database in a fresh in-memory connection."""
    return execute_snapshot(
        database, sql, params, checkpoint=lambda: checkpoint_execution(step=True)
    )


def execute_snapshot(
    database: bytes,
    sql: str,
    params: list[SqlValue] | tuple[SqlValue, ...] | dict[str, SqlValue],
    *,
    checkpoint: Callable[[], None],
) -> SqlRows:
    """Run a query with the caller's trusted host checkpoint."""
    _validate_database(database)
    if type(sql) is not str or "\x00" in sql:
        raise ValueError("SQLite snapshot SQL must be text without NUL")
    if len(sql) > MAX_SQL_BYTES or len(sql.encode("utf-8")) > MAX_SQL_BYTES:
        raise ValueError("SQLite snapshot exceeds the SQL byte limit")
    _check_parameters(params)
    if not hasattr(sqlite3.Connection, "deserialize"):
        raise ValueError("SQLite snapshot support is unavailable on this host")

    ticks = MAX_VM_STEPS // _PROGRESS_INTERVAL
    stopped: ExecutionError | TimeoutError | None = None

    def progress() -> int:
        nonlocal ticks, stopped
        try:
            checkpoint()
        except (ExecutionError, TimeoutError) as error:
            stopped = error
            return 1
        ticks -= 1
        return int(ticks <= 0)

    checkpoint()
    try:
        with closing(sqlite3.connect(":memory:", cached_statements=0)) as conn:
            conn.execute("PRAGMA trusted_schema=OFF")
            trusted_schema = conn.execute("PRAGMA trusted_schema").fetchone()
            if trusted_schema != (0,):
                raise ValueError("SQLite snapshot requires trusted_schema control")
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA temp_store=MEMORY")
            if ("TEMP_STORE=0",) in conn.execute("PRAGMA compile_options"):
                raise ValueError("SQLite snapshot requires in-memory temporary storage")
            for category, bound in (
                (sqlite3.SQLITE_LIMIT_ATTACHED, 0),
                (sqlite3.SQLITE_LIMIT_LENGTH, MAX_DATABASE_BYTES),
                (sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_BYTES),
                (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, MAX_PARAMETERS),
                (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 64),
                (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 16),
                (sqlite3.SQLITE_LIMIT_VDBE_OP, 25_000),
            ):
                conn.setlimit(category, bound)
            conn.set_progress_handler(progress, _PROGRESS_INTERVAL)
            conn.deserialize(database)
            if conn.execute("PRAGMA query_only").fetchone() != (1,) or conn.execute(
                "PRAGMA temp_store"
            ).fetchone() != (2,):
                raise ValueError("SQLite snapshot connection controls are unavailable")
            tables = _snapshot_tables(conn)
            conn.set_authorizer(authorizer(True, snapshot_tables=tables))
            with closing(conn.execute(sql, params)) as cursor:
                rows = _collect_rows(cursor)
            checkpoint()
            return rows
    except (sqlite3.Error, MemoryError) as error:
        if stopped is not None:
            raise stopped from error
        if ticks <= 0 or isinstance(error, MemoryError):
            raise ValueError("SQLite snapshot exceeded its SQL work limit") from error
        # Avoid embedding SQL, schema names, or data in an error message.
        raise ValueError("SQLite snapshot query rejected by SQLite") from error

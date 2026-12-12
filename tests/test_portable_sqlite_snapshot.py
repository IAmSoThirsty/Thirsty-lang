"""Exercise detached SQLite queries and their separate TARL file grant."""

import json
import shutil
import sqlite3
from contextlib import closing

import pytest

from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.sqlite_snapshot import (
    MAX_DATABASE_BYTES,
    MAX_PARAMETERS,
    MAX_RESULT_BYTES,
    MAX_ROWS,
    query_snapshot,
)

from .test_js_source_modules import launch, write

DENY = "when true => DENY\n"
IMPORTS = 'when action == "import" and target in ["thirst::sqlite", "thirst::fs", "thirst::collections"] => ALLOW\n'
READ_SNAPSHOT = 'when action == "read" and target == "thirst::fs.read_bytes:ledger.sqlite3" => ALLOW\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
RECURSIVE_QUERY = (
    "WITH RECURSIVE keep_reading(n) AS (VALUES (1) UNION ALL "
    "SELECT n + 1 FROM keep_reading WHERE n < 1000000) SELECT sum(n) AS t FROM keep_reading"
)


@pytest.fixture
def database():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute(
            "CREATE TABLE items (label, amount, sample, temperature, note)"
        )
        connection.execute(
            "INSERT INTO items VALUES (?, ?, ?, ?, ?)",
            ("💧", 9_007_199_254_740_993, b"\x00\xff", 2.5, None),
        )
        connection.execute("CREATE VIEW names AS SELECT label FROM items")
        connection.commit()
        return connection.serialize()


def test_read_only_named_and_positional_values_preserve_storage_types(database):
    (row,) = query_snapshot(
        database, "SELECT * FROM items WHERE label = :label", {"label": "💧"}
    )
    assert row == {
        "label": "💧",
        "amount": 9_007_199_254_740_993,
        "sample": b"\x00\xff",
        "temperature": 2.5,
        "note": None,
    }
    assert type(row["amount"]) is int and type(row["temperature"]) is float
    assert query_snapshot(database, "SELECT COUNT(*) AS count FROM names") == [
        {"count": 1}
    ]
    assert query_snapshot(
        database, "SELECT sample FROM items WHERE sample = ?", (b"\x00\xff",)
    ) == [{"sample": b"\x00\xff"}]
    assert (
        query_snapshot(database, "SELECT label FROM items WHERE label = ?", ["absent"])
        == []
    )


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE items SET label = 'updated' RETURNING label",
        "ATTACH DATABASE ':memory:' AS extra",
        "PRAGMA database_list",
        "SELECT * FROM pragma_database_list",
        "SELECT random() AS value",
        "SELECT date('now') AS value",
        "SELECT CURRENT_TIMESTAMP AS value",
        "SELECT 1 AS value; SELECT 2 AS value",
    ],
)
def test_snapshot_refuses_statements_outside_its_read_contract(database, sql):
    with pytest.raises(ValueError, match="rejected by SQLite"):
        query_snapshot(database, sql)
    assert query_snapshot(database, "SELECT label FROM items") == [{"label": "💧"}]


def test_snapshot_rejects_virtual_tables_in_its_inventory():
    with closing(sqlite3.connect(":memory:")) as connection:
        try:
            connection.execute("CREATE VIRTUAL TABLE search USING fts5(content)")
        except sqlite3.OperationalError:
            pytest.skip("This SQLite build has no FTS5 module")
        image = connection.serialize()
    with pytest.raises(ValueError, match="virtual and shadow tables"):
        query_snapshot(image, "SELECT 1 AS value")


def test_snapshot_requires_complete_bounded_non_wal_bytes(database):
    with pytest.raises(TypeError, match="immutable bytes"):
        query_snapshot(bytearray(database), "SELECT 1")
    with pytest.raises(ValueError, match="database byte limit"):
        query_snapshot(b"a" * (MAX_DATABASE_BYTES + 1), "SELECT 1")
    with pytest.raises(ValueError, match="incomplete page"):
        query_snapshot(database[:-1], "SELECT 1")
    with pytest.raises(ValueError, match="standalone rollback format"):
        query_snapshot(database[:18] + b"\x02\x02" + database[20:], "SELECT 1")


def test_snapshot_refuses_ambiguous_columns_and_bounds_results_and_inputs(database):
    with pytest.raises(ValueError, match="unique nonempty"):
        query_snapshot(database, "SELECT 1 AS x, 2 AS x")
    with pytest.raises(ValueError, match="SQL byte limit"):
        query_snapshot(database, "SELECT 1 " + " " * (16 * 1024))
    with pytest.raises(ValueError, match="parameter limit"):
        query_snapshot(database, "SELECT 1", [None] * (MAX_PARAMETERS + 1))
    with pytest.raises(ValueError, match="parameter byte limit"):
        query_snapshot(database, "SELECT :p AS p", {"p": b"x" * (128 * 1024 + 1)})
    with pytest.raises(ValueError, match="result row limit"):
        query_snapshot(
            database,
            f"WITH RECURSIVE s(n) AS (VALUES(1) UNION ALL "
            f"SELECT n+1 FROM s WHERE n < {MAX_ROWS + 1}) SELECT n FROM s",
        )
    with pytest.raises(ValueError, match="result byte limit"):
        query_snapshot(database, f"SELECT zeroblob({MAX_RESULT_BYTES + 1}) AS value")


def test_snapshot_vm_budget_and_reference_execution_stop(database):
    with pytest.raises(ValueError, match="SQL work limit"):
        query_snapshot(database, RECURSIVE_QUERY)
    domain = ExecutionDomain(ExecutionLimits(max_steps=2))
    try:
        with (
            pytest.raises(ExecutionStopped, match="step limit exceeded"),
            domain.enter(),
        ):
            query_snapshot(database, RECURSIVE_QUERY)
    finally:
        domain.close()


def snapshot_cli_args(root, host, database, source, policy):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node required for portable SQLite snapshot verification")
    entry = write(root / "report.thirsty", source)
    rules = write(root / "report.tarl", policy)
    (root / "ledger.sqlite3").write_bytes(database)
    if host == "run-js":
        launch(root, "build", entry, "--policy", rules)
        entry = entry.with_suffix(".js")
    return host, entry, "--policy", rules, "--authority", "reviewer"


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_portable_snapshot_preserves_types_and_needs_separate_file_authority(
    tmp_path, database, host
):
    text = """import "thirst::sqlite" as db
import "thirst::fs" as fs
import "thirst::collections" as collections
glass lookup(data) effects [] {
    return db.query_snapshot(data, "SELECT * FROM items WHERE label = :label", {"label": "💧"})
}
drink image = fs.read_bytes("ledger.sqlite3", 1048576)
drink rows = lookup(image)
rows[0][collections.tuple([1, "amount"])] = rows[0].amount
pour rows[0][collections.tuple([true, "amount"])]
pour rows[0].amount
pour rows[0].sample == collections.bytes([0, 255])
pour rows[0].temperature == 2.5
pour rows[0].note == none
pour db.query_snapshot(image, "SELECT COUNT(*) AS n FROM items")[0].n
drink matched = db.query_snapshot(image, "SELECT COUNT(*) AS n FROM items WHERE amount = ? AND sample = ?", [9007199254740993, collections.bytes([0, 255])])
pour matched[0].n
"""
    launch(
        tmp_path,
        *snapshot_cli_args(
            tmp_path, host, database, text, IMPORTS + READ_SNAPSHOT + STDOUT + DENY
        ),
        output="9007199254740993\n9007199254740993\nTrue\nTrue\nTrue\n1\n1\n",
    )
    launch(
        tmp_path,
        *snapshot_cli_args(tmp_path, host, database, text, IMPORTS + STDOUT + DENY),
        code=2,
        output="",
        error="Governance denied",
    )
    assert (tmp_path / "ledger.sqlite3").read_bytes() == database


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_hosts_return_recoverable_errors_for_denied_sql_and_vm_exhaustion(
    tmp_path, database, host
):
    text = (
        """import "thirst::sqlite" as db
import "thirst::fs" as fs
drink image = fs.read_bytes("ledger.sqlite3")
spillage { db.query_snapshot(image, "PRAGMA database_list"); pour "accepted" }
error { pour "denied SQL" }
"""
        + f"""spillage {{ db.query_snapshot(image, {json.dumps(RECURSIVE_QUERY)}); pour "accepted" }}
error {{ pour "limited SQL" }}
"""
    )
    launch(
        tmp_path,
        *snapshot_cli_args(
            tmp_path, host, database, text, IMPORTS + READ_SNAPSHOT + STDOUT + DENY
        ),
        output="denied SQL\nlimited SQL\n",
    )

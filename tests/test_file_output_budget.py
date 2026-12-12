"""Cumulative file payload limits through the reference and Node hosts."""

import io
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pytest

from utf.tarl.pathguard import canonical_path
from utf.thirsty_lang import js_policy
from utf.thirsty_lang.execution import ExecutionLimits, ExecutionStopped
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.node_file_output import (
    BUDGET_ENV,
    FILE_OUTPUT_STOP_STATUS,
    NodeFileOutputBudgetError,
    file_output_budget,
    reserve_file_output,
)

from .test_execution_limits import parse
from .test_file_publication_receipts import inspect
from .test_js_source_modules import launch, write
from .test_portable_binary_files import FS_IMPORT, READ, WRITE, prepare
from .test_stdout_budget import DENY

pytestmark = pytest.mark.skipif(
    sys.platform not in ("linux", "win32"), reason="held output hosts"
)

LIMIT = "file output byte limit exceeded"
TEXT_TARGET = "thirst::fs.write_file_atomic:"


@pytest.mark.parametrize("value", [-1, True, 1.0, "8", 2**63])
def test_limit_validation(value):
    with pytest.raises(ValueError, match="max_file_output_bytes"):
        ExecutionLimits(max_file_output_bytes=value)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_shared_text_and_binary_budget_with_audit_and_fresh_launch(
    tmp_path, host, monkeypatch
):
    guest = tmp_path / "guest"
    final = write(guest / "final.txt", "prior")
    (guest / "input.bin").write_bytes(b"\x00\xff")
    monkeypatch.setenv(BUDGET_ENV.lower(), str(tmp_path / "ambient.sqlite"))
    src, policy = prepare(
        guest,
        host,
        'fs.write_file_atomic("text.txt", "é💧")\n'
        'fs.write_bytes_atomic("binary.bin", fs.read_bytes("input.bin"))\n'
        'fs.write_file_atomic("empty.txt", "")\n'
        'spillage { fs.write_file_atomic("final.txt", "x") }\n'
        'error { pour "recovered" }\n'
        'pour "continued"\n',
        read=(READ + "input.bin",),
        write_targets=(
            TEXT_TARGET + "text.txt",
            WRITE + "binary.bin",
            TEXT_TARGET + "empty.txt",
            TEXT_TARGET + "final.txt",
        ),
    )
    args = (host, src, "--policy", policy, "--authority", "file-writer")
    db = tmp_path / "operator.sqlite"
    launch(
        guest,
        *args,
        "--max-file-output-bytes",
        8,
        "--require-audit",
        "--audit-db",
        db,
        code=1,
        output="",
        error=LIMIT,
    )
    assert final.read_bytes() == b"prior"
    assert (guest / "text.txt").read_bytes() == "é💧".encode()
    assert (guest / "binary.bin").read_bytes() == b"\x00\xff"
    assert (guest / "empty.txt").read_bytes() == b""
    assert not list(guest.glob(".thirsty-stage-*"))
    report = inspect(db)
    assert report["valid"]
    assert [receipt["outcome"] for receipt in report["receipts"]] == ["published"] * 3
    launch(guest, *args, "--max-file-output-bytes", 9, output="continued\n")
    assert final.read_bytes() == b"x"


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_policy_refusal_precedes_exhausted_budget(tmp_path, host):
    src, policy = prepare(tmp_path, host, 'fs.write_file_atomic("denied.txt", "x")\n')
    launch(
        tmp_path,
        host,
        src,
        "--policy",
        policy,
        "--authority",
        "file-writer",
        "--max-file-output-bytes",
        0,
        code=2,
        error="Governance denied",
    )
    assert not (tmp_path / "denied.txt").exists()


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_failed_admitted_write_keeps_its_charge(tmp_path, host):
    source, policy = prepare(
        tmp_path,
        host,
        'spillage { fs.write_file_atomic("missing/report.txt", "ab") }\n'
        'error { pour "failed write handled" }\n'
        'fs.write_file_atomic("later.txt", "x")\n',
        write_targets=(TEXT_TARGET + "missing/report.txt", TEXT_TARGET + "later.txt"),
    )
    launch(
        tmp_path,
        host,
        source,
        "--policy",
        policy,
        "--authority",
        "file-writer",
        "--max-file-output-bytes",
        2,
        code=1,
        output="failed write handled\n",
        error=LIMIT,
    )
    assert not (tmp_path / "missing").exists()
    assert not (tmp_path / "later.txt").exists()


def test_legacy_write_reserves_before_creating_or_truncating(tmp_path):
    old = write(tmp_path / "old.txt", "prior")
    for target in (old, tmp_path / "new.txt"):
        entry = write(
            tmp_path / "legacy.thirsty",
            FS_IMPORT + f'fs.write_file("{target.name}", "too big")\n',
        )
        policy = write(
            tmp_path / "legacy.tarl",
            'when action == "import" and target == "thirst::fs" => ALLOW\n'
            f'when action == "write" and target == {json.dumps(canonical_path(str(target)))} => ALLOW\n'
            + DENY,
        )
        launch(
            tmp_path,
            "run",
            entry,
            "--policy",
            policy,
            "--authority",
            "file-writer",
            "--path-guard-root",
            tmp_path,
            "--max-file-output-bytes",
            1,
            code=1,
            error=LIMIT,
        )
    assert old.read_bytes() == b"prior"
    assert not (tmp_path / "new.txt").exists()


def test_reference_join_counts_output_already_charged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with (
        Interpreter(allow_ungoverned=True) as caller,
        Interpreter(
            allow_ungoverned=True,
            execution_limits=ExecutionLimits(max_file_output_bytes=1),
        ) as definer,
    ):
        quiet = definer.interpret(parse("glass quiet() { return 1 }\nquiet"))
        caller.env.define("quiet", quiet)
        with pytest.raises(ExecutionStopped, match=LIMIT):
            caller.interpret(
                parse(FS_IMPORT + 'fs.write_file_atomic("done.txt", "ab")\nquiet()\n')
            )
    assert (tmp_path / "done.txt").read_bytes() == b"ab"


def broker_call(op, value, **extra):
    request = {
        "op": op,
        "value": value,
        "authority": "file-writer",
        "policy": 'when action in ["read", "write", "import"] => ALLOW\n' + DENY,
        **extra,
    }
    reply, stderr = io.BytesIO(), io.StringIO()
    status = js_policy._serve(
        io.BytesIO(json.dumps(request).encode()), reply, stderr, private_json=True
    )
    return status, reply.getvalue(), stderr.getvalue()


def test_node_keeps_budget_private_inside_guest_tree(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    with file_output_budget(1) as ledger:
        monkeypatch.setenv(BUDGET_ENV, str(ledger))
        name = ledger.relative_to(tmp_path).as_posix()
        private = ledger.parent.relative_to(tmp_path).as_posix()
        for op, path, fields in (
            ("read-file", name, {"limit": 12}),
            ("read-bytes", name, {"limit": 12}),
            ("read-file-chunk", name, {"limit": 12, "offset": "0"}),
            ("file-exists", name, {}),
            ("list-directory", private, {}),
            ("write-file", name, {"text": "x"}),
            ("write-bytes", name, {"hex": "00"}),
            ("make-directory", private + "/sub", {}),
            ("remove-entry", "temp/", {}),
        ):
            status, reply, error = broker_call(op, path, **fields)
            assert status == 2 and not reply and "budget storage" in error, (op, error)
        assert broker_call("write-file", "ordinary.txt", text="x")[:2] == (0, b"1")
        assert (
            broker_call("write-file", "later.txt", text="x")[0]
            == FILE_OUTPUT_STOP_STATUS
        )
    assert not ledger.exists() and not (tmp_path / "later.txt").exists()


def test_node_unavailable_ledger_stops_before_publication(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "missing" / "budget.sqlite3"
    monkeypatch.setenv(BUDGET_ENV, str(missing))
    status, reply, error = broker_call("write-file", "report.txt", text="data")
    assert status == 1 and not reply and "budget unavailable" in error
    assert not missing.exists() and not (tmp_path / "report.txt").exists()


def test_node_concurrent_debits_keep_a_single_balance():
    with file_output_budget(1) as ledger, ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(reserve_file_output, ledger, 1) for _ in range(2)]
        failures = [attempt.exception(timeout=10) for attempt in attempts]
        assert sum(error is None for error in failures) == 1
        (failure,) = [error for error in failures if error is not None]
        assert isinstance(failure, NodeFileOutputBudgetError) and LIMIT in str(failure)
        with pytest.raises(NodeFileOutputBudgetError, match=LIMIT):
            reserve_file_output(ledger, 0)

"""Exercise cumulative source import limits against both execution hosts."""

import shutil
from io import BytesIO

import pytest

from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang import cli, source_limits
from utf.thirsty_lang.execution import ExecutionStopped
from utf.thirsty_lang.interpreter import Interpreter
from utf.thirsty_lang.js_modules import compile_source_closure
from utf.thirsty_lang.module_system import LockedImports
from utf.thirsty_lang.package_manager import PackageManager
from utf.thirsty_lang.source_limits import (
    MAX_SOURCE_IMPORT_BYTES,
    MAX_SOURCE_IMPORT_DEPTH,
    MAX_SOURCE_IMPORTS,
    SourceImportBudget,
    SourceImportLimitError,
)

from .test_execution_limits import parse
from .test_js_source_modules import launch, write

POLICY = "when true => ALLOW\n"
NODE_FILE_LIMIT = 256 * 1024


def import_lines(name, count, *, alias_prefix="part"):
    return "".join(f'import "{name}" as {alias_prefix}{i}\n' for i in range(count))


def test_read_checks_remaining_budget_before_asking_the_stream(monkeypatch):
    monkeypatch.setattr(source_limits, "MAX_SOURCE_IMPORT_BYTES", 5)
    budget = SourceImportBudget()
    assert budget.read(BytesIO(b"123"), 256) == b"123"

    class ObservedStream(BytesIO):
        def read(self, size=-1):
            assert size == 3
            return super().read(size)

    stream = ObservedStream(b"more than two bytes")
    with pytest.raises(SourceImportLimitError, match="total byte limit"):
        budget.read(stream, 256)
    assert stream.tell() == 3


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_node_checks_total_before_parsing_and_charges_cached_sources(
    tmp_path, locked, cached
):
    leaf = tmp_path / "leaf.thirsty"
    leaf.write_bytes(b"//" + b"x" * (NODE_FILE_LIMIT - 4) + b"\r\n")
    write(tmp_path / "late.thirsty", 'pour "must never analyze this unit"\n')
    visits = MAX_SOURCE_IMPORT_BYTES // NODE_FILE_LIMIT
    source = import_lines(leaf.name, visits)
    last = leaf.name if cached else "late.thirsty"
    entry = write(
        tmp_path / "entry.thirsty", source + f'import "{last}" as excessive\n'
    )
    lock = None
    if locked:
        manager = PackageManager(str(tmp_path))
        manager.generate_lock()
        assert manager.write_lock()
        lock = LockedImports(str(tmp_path))
    checked = []

    def check_source(text):
        checked.append(text)
        return cli._check_source(text)

    with pytest.raises(SourceImportLimitError, match="total byte limit"):
        compile_source_closure(entry, parse(entry.read_text()), check_source, lock=lock)
    assert len(checked) == 1
    assert len(checked[0].encode("utf-8")) == NODE_FILE_LIMIT


def test_host_attempt_limits_apply_before_the_next_source_read(tmp_path, capsys):
    write(tmp_path / "shared.thirsty", "drink result = 7\n")
    ordinary = import_lines("shared.thirsty", MAX_SOURCE_IMPORTS)
    entry = write(
        tmp_path / "entry.thirsty", ordinary + 'import "missing.thirsty" as excess\n'
    )
    rules = write(tmp_path / "policy.tarl", POLICY)
    want = "import attempts"
    launch(tmp_path, "build", entry, "--policy", rules, code=1, output="", error=want)
    assert not entry.with_suffix(".js").exists()
    with Interpreter(allow_ungoverned=True) as reference:
        reference.source_directory = tmp_path
        with pytest.raises(ExecutionStopped, match=want):
            reference.interpret(parse(entry.read_text()))
        assert capsys.readouterr().out == ""
        assert (
            reference.interpret(parse('import "shared.thirsty" as fresh\nfresh.result'))
            == 7
        )
    write(entry, ordinary)
    launch(tmp_path, "build", entry, "--policy", rules)
    assert entry.with_suffix(".js").is_file()


@pytest.mark.parametrize(
    "depth", [MAX_SOURCE_IMPORT_DEPTH, MAX_SOURCE_IMPORT_DEPTH + 1]
)
def test_both_entry_points_apply_the_same_active_nesting_ceiling(tmp_path, depth):
    if not shutil.which("node"):
        pytest.skip("Node required for cross-host import validation")
    for index in range(depth):
        text = (
            f'import "part{index + 1}.thirsty" as leaf\n'
            if index + 1 < depth
            else "drink value = 7\n"
        )
        write(tmp_path / f"part{index}.thirsty", text)
    entry = write(tmp_path / "entry.thirsty", 'import "part0.thirsty" as top\npour 7\n')
    rules = write(tmp_path / "policy.tarl", POLICY)
    if depth <= MAX_SOURCE_IMPORT_DEPTH:
        launch(tmp_path, "build", entry, "--policy", rules)
        launch(
            tmp_path,
            "run",
            entry,
            "--policy",
            rules,
            "--authority",
            "operator",
            output="7\n",
        )
        launch(
            tmp_path,
            "run-js",
            entry.with_suffix(".js"),
            "--policy",
            rules,
            "--authority",
            "operator",
            output="7\n",
        )
    else:
        launch(
            tmp_path,
            "build",
            entry,
            "--policy",
            rules,
            code=1,
            output="",
            error="nesting limit",
        )
        launch(
            tmp_path,
            "run",
            entry,
            "--policy",
            rules,
            "--authority",
            "operator",
            code=1,
            output="",
            error="nesting limit",
        )
        assert not entry.with_suffix(".js").exists()


@pytest.mark.parametrize("mode", ["ordinary", "guarded", "locked", "locked_guarded"])
def test_reference_charges_raw_bytes_and_stops_before_the_failing_child(
    tmp_path, mode, monkeypatch, capsys
):
    raw = 'pour "é"\r\n'.encode()
    (tmp_path / "side.thirsty").write_bytes(raw)
    monkeypatch.setattr(source_limits, "MAX_SOURCE_IMPORT_BYTES", 3 * len(raw) - 1)
    runtime = TarlRuntime(PolicyParser.parse(POLICY))
    try:
        with Interpreter().attach_tarl(runtime).set_authority("operator") as reference:
            reference.source_directory = tmp_path
            if "locked" in mode:
                manager = PackageManager(str(tmp_path))
                manager.generate_lock()
                assert manager.write_lock()
                reference.set_locked(LockedImports(str(tmp_path)))
            if "guarded" in mode:
                reference.set_path_guard([str(tmp_path)])
            source = (
                import_lines("side.thirsty", 2)
                + 'spillage { import "side.thirsty" as excessive }\n'
                + 'error { pour "handler" }\npour "later"\n'
            )
            with pytest.raises(ExecutionStopped, match="total byte limit"):
                reference.interpret(parse(source))
            assert capsys.readouterr().out == "é\né\n"
    finally:
        runtime.shutdown()


def test_failed_attempts_also_count_across_cascade_and_reentry(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(source_limits, "MAX_SOURCE_IMPORTS", 2)
    with Interpreter(allow_ungoverned=True) as reference:
        reference.source_directory = tmp_path
        source = """
glass try_import() {
    spillage { import "missing.thirsty" as module_name }
    error { pour "missing" }
}
cascade try_import()
cascade try_import()
cascade try_import()
pour "after exhaustion"
"""
        with pytest.raises(ExecutionStopped, match="import attempts"):
            reference.interpret(parse(source))
        assert capsys.readouterr().out == "missing\nmissing\n"


def test_failed_decode_keeps_captured_bytes_charged(tmp_path, monkeypatch, capsys):
    (tmp_path / "invalid.thirsty").write_bytes(b"\xfe")
    monkeypatch.setattr(source_limits, "MAX_SOURCE_IMPORT_BYTES", 1)
    with Interpreter(allow_ungoverned=True) as reference:
        reference.source_directory = tmp_path
        source = (
            'spillage { import "invalid.thirsty" as invalid }\n'
            'error { pour "invalid encoding" }\n'
        )
        with pytest.raises(ExecutionStopped, match="total byte limit"):
            reference.interpret(parse(source * 2 + 'pour "after exhaustion"\n'))
        assert capsys.readouterr().out == "invalid encoding\n"

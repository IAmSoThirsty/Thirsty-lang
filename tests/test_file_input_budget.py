"""Cumulative file payload accounting across the reference and Node hosts."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from utf.thirsty_lang.execution import FILE_INPUT_LIMIT_ERROR, ExecutionLimits
from utf.thirsty_lang.js_host import _FILE_INPUT_STOP_BRANCH
from utf.thirsty_lang.node_file_output import (
    NodeFileInputBudgetExceeded,
    file_output_budget,
    read_node_file_input,
)

from .test_js_source_modules import launch, write

pytestmark = pytest.mark.skipif(
    sys.platform not in ("linux", "win32"), reason="held input hosts"
)

IMPORTS = 'import "thirst::fs" as fs\nimport "thirst::file_chunks" as chunks\n'
POLICY = (
    'when action == "import" and target in ["thirst::fs", "thirst::file_chunks"] => ALLOW\n'
    'when action == "read" and target in ["thirst::fs.read_file:text.txt", '
    '"thirst::fs.read_file:bad.txt", "thirst::fs.read_bytes:data.bin", '
    '"thirst::file_chunks.read:data.bin"] => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    'when true => DENY\n'
)


def prepare(root, host, body):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node required for portable file input")
    source = write(root / "program.thirsty", IMPORTS + body)
    policy = write(root / "policy.tarl", POLICY)
    if host == "run-js":
        launch(root, "build", source, "--policy", policy)
        source = source.with_suffix(".js")
    return host, source, "--policy", policy, "--authority", "file-reader"


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_budget_shared_by_all_three_read_operations(tmp_path, host):
    (tmp_path / "text.txt").write_bytes("é".encode())
    (tmp_path / "data.bin").write_bytes(b"ab")
    arguments = prepare(
        tmp_path,
        host,
        'pour fs.read_file("text.txt")\n'
        'pour length(fs.read_bytes("data.bin"))\n'
        'spillage { pour length(chunks.read("data.bin", 0, 2)) }\n'
        'error { pour "recovered" }\n',
    )
    launch(
        tmp_path, *arguments, "--max-file-input-bytes", 5, code=1,
        output="é\n2\n", error=FILE_INPUT_LIMIT_ERROR,
    )
    launch(tmp_path, *arguments, "--max-file-input-bytes", 6, output="é\n2\n2\n")


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize(
    ("malformed", "content", "limit"),
    [('fs.read_file("bad.txt")', b"\xff", 1), ('fs.read_file("bad.txt", 1)', b"ab", 2)],
)
def test_rejected_payload_still_charged(tmp_path, host, malformed, content, limit):
    (tmp_path / "bad.txt").write_bytes(content)
    (tmp_path / "data.bin").write_bytes(b"x")
    arguments = prepare(
        tmp_path,
        host,
        f'spillage {{ {malformed} }}\n'
        'error { pour "data rejected" }\n'
        'spillage { fs.read_bytes("data.bin") }\n'
        'error { pour "recovered" }\n'
        'pour "continued"\n',
    )
    launch(
        tmp_path, *arguments, "--max-file-input-bytes", limit, code=1,
        output="data rejected\n", error=FILE_INPUT_LIMIT_ERROR,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_denial_and_exhaustion_precede_open(tmp_path, host):
    arguments = prepare(tmp_path, host, 'fs.read_file("denied.txt")\n')
    launch(
        tmp_path, *arguments, "--max-file-input-bytes", 0, code=2,
        output="", error="Governance denied",
    )
    arguments = prepare(tmp_path, host, 'fs.read_file("text.txt")\n')
    launch(
        tmp_path, *arguments, "--max-file-input-bytes", 0, code=1,
        output="", error=FILE_INPUT_LIMIT_ERROR,
    )


def test_pre_budget_artifact_remains_bound_by_node_input_allowance(tmp_path):
    (tmp_path / "data.bin").write_bytes(b"ab")
    args = prepare(tmp_path, "run-js", 'pour length(fs.read_bytes("data.bin"))\n')
    artifact = args[1]
    generated = artifact.read_text(encoding="utf8")
    assert generated.count(_FILE_INPUT_STOP_BRANCH) == 1
    artifact.write_bytes(generated.replace(_FILE_INPUT_STOP_BRANCH, "", 1).encode())
    launch(tmp_path, *args, "--max-file-input-bytes", 2, output="2\n")
    launch(tmp_path, *args, "--max-file-input-bytes", 1, code=1, output="")


def test_node_ledger_serializes_independent_readers(tmp_path):
    file = tmp_path / "fixture"
    file.write_bytes(b"ab")

    def read(size):
        with file.open("rb") as stream:
            return stream.read(size)

    with file_output_budget(10, input_limit=3) as ledger:
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = [workers.submit(read_node_file_input, ledger, read, 2) for _ in range(2)]
        assert [future.result() for future in results if future.exception() is None] == [b"ab"]
        assert sum(isinstance(future.exception(), NodeFileInputBudgetExceeded) for future in results) == 1
        with pytest.raises(NodeFileInputBudgetExceeded):
            read_node_file_input(ledger, read, 1)


@pytest.mark.parametrize("value", [-1, True, 1.0, "8", 2**63])
def test_invalid_input_limits(value):
    with pytest.raises(ValueError, match="max_file_input_bytes"):
        ExecutionLimits(max_file_input_bytes=value)

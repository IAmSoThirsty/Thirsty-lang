"""Portable pipes and pipelines use ordinary call and authority checks."""

import json

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.context import prepare_context
from utf.thirsty_lang.cli import _check_source
from utf.thirsty_lang.formatter import format
from utf.thirsty_lang.governed_values import governed_call_context

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write


def test_pipe_order_fallback_defaults_and_grouped_formatting(tmp_path):
    program = """drink mut trace: String = ""
glass input() -> Int { trace = trace + "L"; return 3 }
glass stage(value: Int, step: Int = 4) -> Int {
    trace = trace + "C"
    return value + step
}
glass find() { trace = trace + "R"; return stage }
glass second_value() -> Int { trace = trace + "R"; return 8 }
glass tens(n: Int) {
    return glass(m: Int) -> Int { return n * 10 + m }
}
pour (input() | find())
pour (input() | second_value())
pour (input() -> second_value())
pour trace
pour ((2 + 3) -> stage)
pour ((1 | 2) -> stage)
pour (4 -> (5 -> tens))
pour (4 | (5 | tens))
"""
    ast, errors, _ = _check_source(program)
    assert not errors
    formatted = format(ast)
    for name, source in (("original", program), ("formatted", formatted)):
        directory = tmp_path / name
        run_both(
            directory,
            *compile_program(directory, source),
            output="7\n3\n8\nLRCLRLR\n9\n5\n54\n54\n",
        )


def test_imported_constructor_and_first_class_stage_preserve_types(tmp_path):
    library = write(
        tmp_path / "library.thirsty",
        "struct Row { count: Int }\n"
        "glass read(row: Row) -> Int effects [] { return row.count }\n",
    )
    policy = (
        f'when action == "import" and target == {json.dumps(str(library))} => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n"
    )
    source = """import "library.thirsty" as rows
drink constructor = rows.Row
drink read: Any = rows.read
drink row = (7 -> constructor)
pour (row | read)
spillage { ("invalid" | read); pour "unexpected" }
error { pour "rejected argument" }
pour (row | row).count
pour (none -> row).count
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        output="7\nrejected argument\n7\n7\n",
    )


def test_pipe_governed_calls_record_the_assembled_arguments(tmp_path):
    work = tmp_path / "guest"
    source, artifact, policy = compile_program(
        work,
        """module runner: governed
glass count(value: Int, step: Int = 2) -> Int effects []
    requires value > 0 ensures result == value + step {
    return value + step
}
drink call: Any = count
pour (4 | call)
pour (7 -> call)
""",
        'when action == "count" => ALLOW\n'
        'when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    authority = {
        "authority": "tester",
        "authority_subject": "tester",
        "authority_authenticated": False,
        "authority_grants": [],
    }
    expected = {
        prepare_context(
            governed_call_context("count", {"value": value, "step": 2}, authority)
        ).original_context_hash
        for value in (4, 7)
    }
    for command, entry, host in (
        ("run", source, "reference"),
        ("run-js", artifact, "node"),
    ):
        archive_path = tmp_path / f"{host}.sqlite3"
        launch(
            work,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--audit-db",
            archive_path,
            "--require-audit",
            output="6\n9\n",
        )
        with TarlAuditArchive(str(archive_path), create=False) as archive:
            assert archive.verify_chain().valid
            proofs = [
                proof
                for proof in archive.query(verdict="ALLOW")
                if proof.matched_condition == 'action == "count"'
            ]
        assert len(proofs) == 2
        assert all(proof.launch_binding.host == host for proof in proofs)
        assert {proof.original_context_hash for proof in proofs} == expected


@pytest.mark.parametrize("operator", ["|", "->"])
def test_pipe_preserves_caller_effect_bound(tmp_path, operator):
    source = (
        'glass publish(value: Int) effects [write "stdout"] { pour value }\n'
        f"glass forwarded(stage: Any) effects [] {{ 7 {operator} stage }}\n"
        'spillage { forwarded(publish) } error { pour "recovered" }\n'
        'pour "unreachable"\n'
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        code=2,
        output="",
        error="declared bound",
    )


def test_pipes_share_the_normal_call_depth_limit(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass first(value: Int) -> Int { return value -> second }
glass second(value: Int) -> Int { return value | first }
pour (1 | first)
""",
    )
    for command, entry in (("run", source), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-call-depth",
            "4",
            code=1,
            output="",
            error="call depth limit exceeded",
        )

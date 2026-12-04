"""Awaited cascades preserve the checked call path on both hosts."""

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.context import prepare_context
from utf.thirsty_lang.governed_values import governed_call_context

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch


def test_cascade_returns_completed_values_in_expressions_and_statements(tmp_path):
    program = """glass increase(value: Int, step: Int = 2) -> Int {
    return value + step
}
glass nested(value: Int) -> Int {
    return cascade increase(step: 3, value: value)
}
glass completed(value: Int) { cascade nested(value) }
pour (cascade completed(5))
pour ((cascade 7) | increase)
"""
    run_both(tmp_path, *compile_program(tmp_path, program), output="8\n9\n")


def test_cascade_evaluates_callee_and_arguments_once_in_order(tmp_path):
    program = """drink mut trace: String = ""
glass choose(stage: Any) { trace = trace + "L"; return stage }
glass argument() -> Int { trace = trace + "A"; return 4 }
glass double(value: Int) -> Int { trace = trace + "V"; return value * 2 }
glass invoke(stage: Any) { return cascade choose(stage)(argument()) }
pour invoke(double)
spillage { invoke(0); pour "unexpected" }
error { pour "invalid callee" }
pour trace
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="8\ninvalid callee\nLAVLA\n",
    )


def test_cascade_governed_calls_audit_named_and_default_bindings(tmp_path):
    work = tmp_path / "guest"
    source, artifact, policy = compile_program(
        work,
        """module runner: governed
glass count(value: Int, step: Int = 2) -> Int effects []
    requires value > 0 ensures result == value + step {
    return value + step
}
drink call: Any = count
pour (cascade call(value: 4))
pour (cascade call(step: 3, value: 7))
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
            governed_call_context("count", {"value": value, "step": step}, authority)
        ).original_context_hash
        for value, step in ((4, 2), (7, 3))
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
            output="6\n10\n",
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


@pytest.mark.parametrize(
    "body",
    [
        "glass forward(stage: Any) effects [] { cascade stage() }\n" "forward(publish)",
        "glass make(stage: Any) effects [] { return glass() { cascade stage() } }\n"
        "drink forwarded: Any = make(publish)\n"
        "cascade forwarded()",
    ],
    ids=["caller-bound", "definer-bound"],
)
def test_cascade_keeps_effect_denial_terminal(tmp_path, body):
    program = (
        'glass publish() effects [write "stdout"] { pour "blocked" }\n'
        f'cleanup {{ spillage {{ {body} }} error {{ pour "recovered" }} }}'
        ' finally { pour "finalized" }\n'
        'pour "unreachable"\n'
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        code=2,
        output="",
        error="declared bound",
    )


def test_nested_cascades_share_the_normal_call_depth_limit(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass first(value: Int) -> Int { return cascade second(value) }
glass second(value: Int) -> Int { return cascade first(value) }
pour (cascade first(1))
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

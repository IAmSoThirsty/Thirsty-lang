"""Exercise governed function contracts through both real host entry points."""

import json

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.context import prepare_context
from utf.thirsty_lang.governed_values import (
    MAX_INTEGER_BITS,
    MAX_UTF8_BYTES,
    NATIVE_MARKER,
    governed_call_context,
)

from .test_function_effect_bounds import compile_program, run_both
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

CALL = (
    'when action == "count" => ALLOW\n'
    'when action == "write" => ALLOW\n'
    "when true => DENY\n"
)


def test_typed_bound_named_and_default_arguments_preserve_the_policy_proof(tmp_path):
    root = tmp_path / "guest"
    source, artifact, policy = compile_program(
        root,
        """module portable: governed
glass count(value: Int, step: Int = 2) -> Int effects []
    requires value > 0 ensures result == value + step invariant step > 0 {
    return value + step
}
drink call: Any = count
pour call(value: 4)
pour call(step: 3, value: 4)
""",
        CALL,
    )
    for host, entry in (("run", source), ("run-js", artifact)):
        archive_path = tmp_path / f"{host}.sqlite3"
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--audit-db",
            archive_path,
            "--require-audit",
            output="6\n7\n",
        )
        with TarlAuditArchive(str(archive_path), create=False) as archive:
            assert archive.verify_chain().valid
            recorded = [
                proof
                for proof in archive.query(verdict="ALLOW")
                if proof.matched_condition == 'action == "count"'
            ]
        assert len(recorded) == 2
        assert all(
            proof.launch_binding
            and proof.launch_binding.host
            == ("node" if host == "run-js" else "reference")
            and proof.context_schema_validation_status == "passed"
            for proof in recorded
        )
        authority = {
            "authority": "tester",
            "authority_subject": "tester",
            "authority_authenticated": False,
            "authority_grants": [],
        }
        assert {proof.original_context_hash for proof in recorded} == {
            prepare_context(
                governed_call_context("count", {"value": 4, "step": step}, authority)
            ).original_context_hash
            for step in (2, 3)
        }


@pytest.mark.parametrize(
    "requires, ensures, invariant, expected",
    [
        ("false", "true", "true", ""),
        ("true", "true", "false", ""),
        ("true", "false", "true", "body\n"),
        ("true", "true", "gate[0] == 0", "body\n"),
    ],
)
def test_contract_denial_is_terminal_at_its_declared_boundary(
    tmp_path, requires, ensures, invariant, expected
):
    case = f"""module terminal: governed
glass count(gate: Reservoir[Int]) requires {requires}
    ensures {ensures} invariant {invariant} {{
    pour "body"
    gate[0] = 1
    return 1
}}
spillage {{ count([0]) }} error {{ pour "handler" }}
pour "continued"
"""
    source, artifact, policy = compile_program(tmp_path, case, CALL)
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=2,
        output=expected,
        error="Governance denied",
    )


def test_policy_denial_precedes_body_on_both_hosts(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        'glass count() requires true { pour "body" }\ncount()\n',
        'when action == "count" => DENY\nwhen true => ALLOW\n',
    )
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="Governance denied"
    )


@pytest.mark.parametrize(
    "clauses, expected",
    [
        ("requires mutate(sample)", ""),
        ("ensures mutate(result)", "body\n"),
    ],
)
def test_predicates_cannot_change_the_admitted_snapshot(tmp_path, clauses, expected):
    program = f"""glass mutate(value: Reservoir[Int]) -> Bool {{
    value[0] = 2
    return true
}}
glass count(sample: Reservoir[Int]) {clauses} {{
    pour "body"
    return sample
}}
count([1])
"""
    source, artifact, policy = compile_program(tmp_path, program, CALL)
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=2,
        output=expected,
        error="context changed",
    )


def test_conflicting_dotted_context_denies_before_predicates(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass predicate() -> Bool { pour "predicate"; return true }
glass count(payload) requires predicate() { pour "body" }
count({"account": {"approved": true}, "account.approved": false})
""",
        CALL,
    )
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="Governance denied"
    )


def test_equivalent_dotted_context_reaches_predicates(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass count(payload) requires payload["account.approved"] { return 1 }
pour count({"account": {"approved": true}, "account.approved": true})
""",
        CALL,
    )
    run_both(tmp_path, source, artifact, policy, output="1\n")


@pytest.mark.parametrize(
    "n, status", [(9_007_199_254_740_992, 2), (9_007_199_254_740_993, 0)]
)
def test_native_fields_reach_tarl_with_exact_integer_precision(tmp_path, n, status):
    source, artifact, policy = compile_program(
        tmp_path,
        f"""module native: governed
struct Row {{ amount: Int }}
glass count(row: Row) -> Int effects [] requires row.amount > 0
    ensures result == row.amount {{
    return row.amount
}}
count(Row({n}))
""",
        'when action == "count" and row.fields.amount > 9007199254740992 => ALLOW\n'
        "when true => DENY\n",
    )
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=status,
        output="",
        error="Governance denied" if status else None,
    )


def test_governed_names_preserve_the_source_unicode_grammar(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """struct Box² { amount: Int }
glass count²(value²: Box²) -> Int effects [] requires value².amount > 0
    ensures result == value².amount {
    return value².amount
}
pour count²(Box²(11))
""",
        'when action == "count²" => ALLOW\n'
        'when action == "write" => ALLOW\n'
        "when true => DENY\n",
    )
    run_both(tmp_path, source, artifact, policy, output="11\n")


def test_governed_source_export_keeps_its_contract_and_effect_bound(tmp_path):
    write(
        tmp_path / "library.thirsty",
        """module library: governed
glass count(value: Int) -> Int effects [] requires value > 0
    ensures result == value + 1 {
    return value + 1
}
""",
    )
    source, artifact, policy = compile_program(
        tmp_path,
        """module caller: governed
import "./library.thirsty" as library
drink call: Any = library.count
pour call(4)
""",
        'when action == "import" => ALLOW\n' + CALL,
    )
    run_both(tmp_path, source, artifact, policy, output="5\n")


def test_nested_governed_closure_contract_uses_its_own_lexical_bindings(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass factory(base: Int) {
    glass count(offset: Int) -> Int effects []
        requires offset > 0 ensures result == base + offset {
        return base + offset
    }
    return count
}
drink call: Any = factory(7)
drink base = 99
pour call(3)
""",
        CALL,
    )
    run_both(tmp_path, source, artifact, policy, output="10\n")


def test_nested_enum_range_and_result_project_on_both_hosts(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """module native: governed
import "thirst::range" as ranges
enum State { Ready }
glass count(items: Reservoir[Any]) requires true
    ensures result[0] == State.Ready {
    return items
}
pour length(count([State.Ready, ranges.between(1, 3), result ok(8)]))
""",
        'when action == "import" => ALLOW\n' + CALL,
    )
    run_both(tmp_path, source, artifact, policy, output="3\n")


def test_argument_conflicting_with_host_authority_is_denied(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        'glass count(authority: String) requires true { pour "body" }\n'
        'count("a different subject")\n',
        CALL,
    )
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="Governance denied"
    )


def test_governed_predicates_and_body_cannot_widen_ambient_effects(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass outside() -> Bool { pour "blocked"; return true }
glass count() effects [] requires outside() { return 1 }
count()
""",
        "when true => ALLOW\n",
    )
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="declared bound"
    )


def test_runtime_return_type_is_checked_before_postcondition(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """glass observe() -> Bool { pour "postcondition"; return true }
glass count(value: Any) -> Int ensures observe() { return value }
spillage { count("wrong return type") } error { pour "type error" }
""",
        CALL,
    )
    run_both(tmp_path, source, artifact, policy, output="type error\n")


@pytest.mark.parametrize(
    "payload",
    [
        {NATIVE_MARKER: {"profile": "unexpected"}},
        {"nested." + NATIVE_MARKER: True},
        "x" * MAX_UTF8_BYTES,
        2**MAX_INTEGER_BITS,
    ],
    ids=["forged-native", "reserved-dotted", "text-budget", "integer-budget"],
)
def test_private_governed_request_refuses_invalid_projection(payload):
    request = envelope(CALL, "governed-call")
    request.update(
        call_fields=["payload"], name="count", value=json.dumps({"payload": payload})
    )
    code, output, error = exchange(request, private_json=True)
    assert (code, output) == (2, b"")
    assert "invalid governed context" in error

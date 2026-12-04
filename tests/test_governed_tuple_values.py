"""Demand equivalent governed tuple snapshots from the reference and Node hosts."""

import json
import shutil

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.context import prepare_context
from utf.thirsty_lang.governed_values import (
    MAX_DEPTH,
    MAX_NODES,
    NATIVE_MARKER,
    NATIVE_PROFILE,
    GovernedValueError,
    governed_call_context,
    project_governed_context,
)
from utf.thirsty_lang.js_governed import decode_governed_snapshot

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_binary_values import AUTHORITY, expected_node
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

ALLOW = "when true => ALLOW\n"


def tuple_node(*items):
    return {
        NATIVE_MARKER: {
            "profile": NATIVE_PROFILE,
            "kind": "tuple",
            "name": "Tuple",
        },
        "items": list(items),
    }


def test_exact_tuples_keep_order_type_and_owned_nested_values():
    nested = {"numbers": [5]}
    original = {"entry": (True, nested, (), b"\x01\xff", [3])}
    expected = {
        "entry": tuple_node(
            True, {"numbers": [5]}, tuple_node(), expected_node(b"\x01\xff"), [3]
        )
    }
    observed = project_governed_context(original)
    assert observed == expected
    assert decode_governed_snapshot(json.dumps(expected)) == expected
    assert project_governed_context({"entry": list(original["entry"])}) != expected
    assert project_governed_context({"entry": original["entry"][::-1]}) != expected
    nested["numbers"][0] = 6
    assert observed == expected
    assert project_governed_context(original) != observed


def test_tuples_use_the_same_cycle_depth_and_node_limits():
    class ForeignTuple(tuple):
        pass

    with pytest.raises(GovernedValueError, match="unsupported"):
        project_governed_context({"entry": ForeignTuple((1,))})
    items = []
    cycle = (items,)
    items.append(cycle)
    with pytest.raises(GovernedValueError, match="cyclic"):
        project_governed_context({"entry": cycle})
    with pytest.raises(GovernedValueError, match="node budget"):
        project_governed_context({"entry": (1,) * MAX_NODES})

    value = 42
    wire = 42
    for _ in range(MAX_DEPTH // 2 + 1):
        value = (value,)
        wire = tuple_node(wire)
    with pytest.raises(GovernedValueError, match="depth budget"):
        project_governed_context({"entry": value})
    with pytest.raises(ValueError, match="depth budget"):
        decode_governed_snapshot(json.dumps({"entry": wire}))


@pytest.mark.parametrize(
    "changes",
    [
        {"items": {"0": 7}},
        {"items": None},
        {"extra": True},
        {NATIVE_MARKER: {"profile": NATIVE_PROFILE, "kind": "tuple", "name": "Bytes"}},
        {
            NATIVE_MARKER: {
                "profile": NATIVE_PROFILE,
                "kind": "tuple",
                "name": "Tuple",
                "scope_id": "unexpected",
            }
        },
    ],
)
def test_broker_rejects_malformed_tuple_envelopes(changes):
    request = {
        **envelope(ALLOW, "governed-call"),
        "call_fields": ["batch"],
        "name": "review",
        "value": json.dumps({"batch": {**tuple_node(7), **changes}}),
    }
    status, output, diagnostic = exchange(request, private_json=True)
    assert status == 2 and output == b"" and "invalid governed context" in diagnostic


def test_projection_rejects_tuple_metadata_and_new_fields_from_guest_maps():
    with pytest.raises(GovernedValueError, match="reserved native metadata"):
        project_governed_context({"batch": tuple_node(7)})

    equivalent = {"batch": {"record": (7,), "record.items": [7]}}
    wire = {"batch": {"record": tuple_node(7), "record.items": [7]}}
    assert project_governed_context(equivalent) == wire
    assert decode_governed_snapshot(json.dumps(wire)) == wire
    with pytest.raises(GovernedValueError, match="unexpected field in governed Tuple"):
        project_governed_context({"batch": {"record": (7,), "record.extra": 8}})
    with pytest.raises(ValueError, match="unexpected field in governed Tuple"):
        decode_governed_snapshot(
            json.dumps({"batch": {"record": tuple_node(7), "record.extra": 8}})
        )


def test_policy_and_proof_distinguish_a_tuple_from_a_json_array(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for portable tuple admission")
    root = tmp_path / "guest"
    qualifier = (
        'action == "review" '
        'and VALUE_OR(batch.__thirsty_native__.kind, "") == "tuple" '
        "and LEN(batch.items) == 2"
    )
    policy_text = (
        'when action == "import" and VALUE_OR(target, "") == "thirst::collections" => ALLOW\n'
        'when action == "write" and VALUE_OR(target, "") == "stdout" => ALLOW\n'
        f"when {qualifier} => ALLOW\n"
        "when true => DENY\n"
    )
    program = """import "thirst::collections" as collections
glass review(batch: Tuple[Int]) -> Tuple[Int]
    requires batch[0] == 7 ensures result[0] == 8 {
    pour "reviewed"
    return batch[::-1]
}
drink result = review(collections.tuple([7, 8]))
pour result[0]
"""
    source = write(root / "review.thirsty", program)
    artifact = source.with_suffix(".js")
    policy = write(root / "review.tarl", policy_text)
    schema = write(
        root / "schema.json",
        """{
  "fields": [
    {"name": "action", "kinds": ["string"]},
    {"name": "target", "kinds": ["string"], "required": false},
    {"name": "batch.__thirsty_native__.kind", "kinds": ["string"], "required": false},
    {"name": "batch.items", "kinds": ["list"], "required": false}
  ]
}""",
    )
    launch(root, "build", source, "--policy", policy, "--context-schema", schema)
    expected_hash = prepare_context(
        governed_call_context("review", {"batch": tuple_node(7, 8)}, AUTHORITY)
    ).original_context_hash
    for host, entry in (("run", source), ("run-js", artifact)):
        archive_path = tmp_path / f"tuples-{host}.sqlite3"
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reviewer",
            "--audit-db",
            archive_path,
            "--require-audit",
            "--context-schema",
            schema,
            output="reviewed\n8\n",
        )
        with TarlAuditArchive(str(archive_path), create=False) as archive:
            assert archive.verify_chain().valid
            proofs = [
                proof
                for proof in archive.query(verdict="ALLOW")
                if proof.matched_condition == qualifier
            ]
        (proof,) = proofs
        assert proof.original_context_hash == expected_hash

    impostor = program.replace("batch: Tuple[Int]", "batch: Any").replace(
        "review(collections.tuple([7, 8]))", "review([7, 8])"
    )
    write(source, impostor)
    launch(root, "build", source, "--policy", policy, "--context-schema", schema)
    for host, entry in (("run", source), ("run-js", artifact)):
        launch(
            root,
            host,
            entry,
            "--policy",
            policy,
            "--context-schema",
            schema,
            "--authority",
            "reviewer",
            code=2,
            output="",
            error="governance denied",
        )


@pytest.mark.parametrize(
    ("clause", "visible"),
    [("requires revise(batch)", ""), ("ensures revise(result)", "body\n")],
)
def test_nested_mutable_members_participate_in_live_checks(tmp_path, clause, visible):
    source, artifact, policy = compile_program(
        tmp_path,
        f"""import "thirst::collections" as collections
glass revise(values: Tuple[Reservoir[Int]]) -> Bool {{
    values[0][0] = 8
    return true
}}
glass review(batch: Tuple[Reservoir[Int]]) -> Tuple[Reservoir[Int]] {clause} {{
    pour "body"
    return batch
}}
review(collections.tuple([[7]]))
""",
        ALLOW,
    )
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=2,
        output=visible,
        error="context changed",
    )


def test_extra_tuple_field_is_denied_before_the_entry_predicate(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        """import "thirst::collections" as collections
glass seen() -> Bool { pour "predicate"; return true }
glass review(batch) requires seen() { pour "body" }
review({"record": collections.tuple([7]), "record.extra": 8})
""",
        ALLOW,
    )
    run_both(
        tmp_path, source, artifact, policy, code=2, output="", error="governance denied"
    )

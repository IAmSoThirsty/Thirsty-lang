"""Bounded array contracts for checked JSON, on both execution hosts."""

import json
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_js_source_modules import launch, write
from .test_json_schema import ALLOW, checked

BATCH = {
    "type": "array",
    "minItems": 2,
    "prefixItems": [{"const": 2}],
    "items": {"enum": ["build", "review", "deliver"]},
    "uniqueItems": True,
    "contains": {"const": "review"},
    "minContains": 1,
    "maxContains": 1,
}


def test_array_positions_and_unrestricted_tail():
    positions = {"type": "array", "prefixItems": [True, {"type": "integer"}]}
    for data in ([], ["x"], [None, 3], [False, 3, ["untyped"]]):
        assert checked(data, positions) == data
    with pytest.raises(ValueError, match='"/1" \\(type\\)'):
        checked([2, True], positions)
    with pytest.raises(ValueError, match='"/2"'):
        checked([2, 3, 4], {**positions, "items": False})
    assert checked([2, "review"], BATCH) == [2, "review"]
    with pytest.raises(ValueError, match="minItems"):
        checked([2], BATCH)
    assert checked(None, {**BATCH, "type": ["null", "array"]}) is None


@pytest.mark.parametrize(
    "data",
    [
        [0, -0.0],
        [1.0, 1],
        [None, None],
        [False, False],
        ["é", "\u00e9"],
        [{"a": 1, "b": [2, False]}, {"b": [2.0, False], "a": 1.0}],
        [[{"nested": "private"}], [{"nested": "private"}]],
    ],
)
def test_unique_items_uses_json_value_equality_and_redacts_values(data):
    with pytest.raises(ValueError) as issue:
        checked(data, {"type": "array", "uniqueItems": True})
    assert str(issue.value) == 'JSON schema mismatch at "/1" (uniqueItems)'
    assert checked(data, {"type": "array", "uniqueItems": False}) == data


def test_distinct_boolean_numeric_unicode_and_ordered_values():
    data = [
        True,
        1,
        False,
        0,
        None,
        "é",
        "e\u0301",
        [1, 2],
        [2, 1],
        {},
        [],
        {"x": False},
        {"x": 0},
        {"a": 1},
        {"b": 1},
    ]
    assert checked(data, {"type": "array", "uniqueItems": True}) == data
    with pytest.raises(ValueError, match="uniqueItems"):
        checked([2, 2.0], {"type": "array", "prefixItems": [True], "uniqueItems": True})


@pytest.mark.parametrize(
    ("data", "limits", "accept"),
    [
        ([], {}, False),
        ([], {"minContains": 0}, True),
        ([True], {}, False),
        ([1], {}, True),
        ([1, 1.0, False], {"minContains": 2, "maxContains": 2}, True),
        ([1, 1.0, False], {"maxContains": 1}, False),
        ([2], {"minContains": 0, "maxContains": 0}, True),
        ([1], {"minContains": 0, "maxContains": 0}, False),
        ([2, 1, False], {"minContains": 2}, False),
    ],
)
def test_contains_counts_whole_array_including_prefix(data, limits, accept):
    rule = {"type": "array", "prefixItems": [True], "contains": {"const": 1}, **limits}
    if accept:
        assert checked(data, rule) == data
    else:
        with pytest.raises(ValueError, match=r"\((contains|minContains|maxContains)\)"):
            checked(data, rule)


@pytest.mark.parametrize(
    "bad",
    [
        {"prefixItems": []},
        {"prefixItems": True},
        {"prefixItems": [True, {}]},
        {"prefixItems": [{"$ref": "#/$defs/missing"}]},
        {"uniqueItems": 1},
        {"uniqueItems": None},
        {"contains": 1},
        {"contains": {"type": "string", "items": False}},
        {"contains": False, "minContains": True},
        {"contains": False, "maxContains": 1.0},
        {"contains": True, "minContains": -1},
        {"contains": True, "maxContains": -1},
        {"contains": True, "minContains": 3, "maxContains": 2},
        {"minContains": 0},
        {"maxContains": 1},
    ],
)
def test_invalid_keywords_rejected_even_in_unused_alternatives(bad):
    for rule in ({"type": "array", **bad}, {"type": "object", **bad}):
        with pytest.raises(ValueError, match="JSON schema"):
            checked([], {"anyOf": [True, rule]})


def test_references_and_structural_descent():
    ref = {"$ref": "#/$defs/node"}
    schema = {
        "$defs": {
            "node": {
                "anyOf": [
                    {"const": "leaf"},
                    {"type": "array", "prefixItems": [ref], "contains": ref},
                ]
            }
        },
        **ref,
    }
    assert checked([["leaf"]], schema) == [["leaf"]]
    with pytest.raises(ValueError, match="anyOf"):
        checked([["bad", "leaf"]], schema)
    with pytest.raises(ValueError, match="cycle"):
        checked([], {"$defs": {"node": ref}, "type": "array", "contains": ref})


@pytest.mark.parametrize(
    "constraint",
    [
        {"uniqueItems": True},
        {"contains": {"const": 0}, "minContains": 0},
        {"prefixItems": [True, {"enum": [0]}]},
    ],
)
@pytest.mark.parametrize("document", ["[0,1e-9999]", "[0,9007199254740993.0]"])
def test_precision_failure_cannot_be_reinterpreted_as_a_mismatch(document, constraint):
    rule = {"anyOf": [{"type": "array", **constraint}, True]}
    with pytest.raises(ValueError, match="lose precision"):
        STDLIB_MODULES["thirst::json"]()["parse_checked"](document, json.dumps(rule))


def test_array_work_budget_exact_boundary_and_logical_alternatives():
    # 1 root, 99,999 comparison keys, 99,999 contains visits, one allOf.
    items = list(range(99_999))
    rule = {"type": "array", "uniqueItems": True, "contains": True, "allOf": [True]}
    assert checked(items, rule) == items
    for wrapper in (
        {"anyOf": [rule, True]},
        {"not": rule},
        {**rule, "allOf": [True, True]},
    ):
        with pytest.raises(ValueError, match="work limit"):
            checked(items, wrapper)


def test_array_rejection_does_not_charge_result_and_success_charges_once():
    with (
        closing(ExecutionDomain(ExecutionLimits(max_total_sequence_units=1))) as domain,
        pytest.raises(ExecutionStopped, match="total sequence"),
        domain.enter(),
    ):
        with pytest.raises(ValueError, match="uniqueItems"):
            checked(["secret", "secret"], {"type": "array", "uniqueItems": True})
        assert checked([1], {"type": "array", "contains": True}) == [1]
        checked([1], {"type": "array", "contains": True})


@pytest.mark.parametrize(
    ("doc", "code", "error"),
    [
        (None, 0, None),
        ('[1,"review"]', 1, "(const)"),
        ('[2,"review","review"]', 1, "(uniqueItems)"),
        ('[2,"build"]', 1, "(minContains)"),
        ('[2,"review","secret"]', 1, "(enum)"),
        ('[2,"review"]', 2, "thirst::json"),
    ],
)
def test_batch_guide_and_effect_boundary_on_both_hosts(tmp_path, doc, code, error):
    if not shutil.which("node"):
        pytest.skip("Node is required for governed host parity")
    if doc is None:
        guide = (
            Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
        )
        section = guide.read_text(encoding="utf8").split(
            "#### Validate an ordered batch\n", 1
        )[1]
        program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    else:
        program = (
            'import "thirst::json" as json\n'
            f"drink batch = json.parse_checked({json.dumps(doc)}, {json.dumps(json.dumps(BATCH))})\n"
            'pour "accepted"\n'
        )
    source = write(tmp_path / "batch.thirsty", program)
    policy = write(
        tmp_path / "reader.tarl", ALLOW if code != 2 else "when true => DENY\n"
    )
    launch(tmp_path, "build", source, "--policy", policy)
    for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reader",
            code=code,
            output="accepted\n" if code == 0 else "",
            error=error,
        )


def test_maximum_matches_checks_all_records_after_the_minimum():
    rule = {
        "type": "array",
        "uniqueItems": True,
        "contains": {
            "type": "object",
            "properties": {"step": {"const": "review"}},
            "required": ["step"],
        },
        "maxContains": 1,
    }
    records = [{"step": "review", "id": "private"}, {"other": 5}]
    assert checked(records, rule) == records
    with pytest.raises(ValueError) as caught:
        checked([*records, {"step": "review", "id": "secret"}], rule)
    assert str(caught.value) == "JSON schema mismatch at the root (maxContains)"


def test_zero_maximum_requires_an_explicit_zero_minimum():
    with pytest.raises(ValueError, match="Invalid JSON schema range"):
        checked([], {"type": "array", "contains": True, "maxContains": 0})

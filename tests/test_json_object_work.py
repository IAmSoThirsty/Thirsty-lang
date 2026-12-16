"""Every inspected field draws from the checked JSON work budget."""

import json
import shutil
from contextlib import closing

import pytest

from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)

from .test_js_source_modules import launch, write
from .test_json_schema import ALLOW, checked


def repeated_record(mode, width=255):
    keys = [str(i) for i in range(997)] + ["x" * width]
    record = dict.fromkeys(keys)
    rule = {"type": "object"}
    if mode == "properties":
        rule["properties"] = {"optional": False}
    elif mode == "required":
        rule["required"] = keys
    else:
        assert mode == "unrestricted"
        rule["additionalProperties"] = True
    # One root and 199 pairs of reference + object visits. Each inspection
    # costs 998 short keys and one additional unit per full 256 characters.
    tail = 999 - 199 * (width // 256)
    schema = {
        "$defs": {"record": rule},
        "allOf": [{"$ref": "#/$defs/record"}] * 199 + [True] * tail,
    }
    return record, schema


@pytest.mark.parametrize("mode", ["required", "properties"])
@pytest.mark.parametrize("width", [255, 256, 512])
def test_required_and_member_scans_share_the_exact_work_limit(mode, width):
    value, schema = repeated_record(mode, width)
    assert checked(value, schema) == value
    schema["allOf"].append(True)
    with pytest.raises(ValueError, match="work limit"):
        checked(value, schema)


def test_unconstrained_keys_are_not_scanned():
    value, schema = repeated_record("unrestricted")
    schema["allOf"].extend([True] * 1000)
    assert checked(value, schema) == value


@pytest.mark.parametrize("logic", ["anyOf", "oneOf", "not"])
def test_failed_key_scan_cannot_turn_into_a_matching_alternative(logic):
    value, schema = repeated_record("properties")
    definitions = schema.pop("$defs")
    wrapper = {
        "$defs": definitions,
        logic: schema if logic == "not" else [schema, True],
    }
    with pytest.raises(ValueError, match="work limit"):
        checked(value, wrapper)


def test_required_lookup_and_subsequent_member_selection_each_cost_work():
    value = {str(i): None for i in range(499)}
    fields = {"type": "object", "required": list(value), "properties": {"extra": False}}
    schema = {
        "$defs": {"fields": fields},
        "allOf": [{"$ref": "#/$defs/fields"}] * 199 + [True] * 999,
    }
    assert checked(value, schema) == value
    schema["allOf"].append(True)
    with pytest.raises(ValueError, match="work limit"):
        checked(value, schema)


def test_object_work_failure_does_not_reserve_result_units():
    value, schema = repeated_record("required")
    schema["allOf"].append(True)
    with closing(
        ExecutionDomain(ExecutionLimits(max_total_sequence_units=1))
    ) as domain:
        with pytest.raises(ExecutionStopped, match="total sequence"), domain.enter():
            with pytest.raises(ValueError, match="work limit"):
                checked(value, schema)
            assert checked("x", True) == "x"
            checked("x", True)


@pytest.mark.parametrize("overflow", [False, True])
def test_object_limit_on_both_hosts_before_publication(tmp_path, overflow):
    if not shutil.which("node"):
        pytest.skip("Node required for governed host parity")
    value, schema = repeated_record("properties", 256)
    if overflow:
        schema["allOf"].append(True)

    def literal(obj):
        return json.dumps(json.dumps(obj, separators=(",", ":")))

    source = write(
        tmp_path / "fields.thirsty",
        'import "thirst::json" as json\n'
        f"drink record = json.parse_checked({literal(value)}, {literal(schema)})\n"
        'pour "validated"\n',
    )
    policy = write(tmp_path / "fields.tarl", ALLOW)
    launch(tmp_path, "build", source, "--policy", policy)
    for command, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "reporter",
            code=1 if overflow else 0,
            output="" if overflow else "validated\n",
            error="work limit" if overflow else None,
        )

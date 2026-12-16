"""Version and option checks at both governed JSON input boundaries."""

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

PARSE = STDLIB_MODULES["thirst::json"]()["parse_checked"]
RULE = {
    "type": "object",
    "required": ["version", "unit"],
    "properties": {
        "version": {"type": "integer", "const": 2},
        "unit": {"enum": ["ms", "s"]},
    },
    "additionalProperties": False,
}


@pytest.mark.parametrize(
    "literal",
    [
        None,
        False,
        True,
        0,
        -2,
        0.5,
        "",
        "e\u0301",
        [],
        {},
        {"allowed": [True, 0, None], "$ref": "data"},
        ["number", "1", "+0"],
        10**100 + 17,
    ],
)
def test_const_and_enum_preserve_json_values(literal):
    data = checked(literal, {"const": literal, "enum": [literal]})
    assert type(data) is type(literal)
    assert data == literal


@pytest.mark.parametrize(
    "left,right",
    [
        (True, 1),
        (False, 0),
        ("1", 1),
        (None, False),
        ("é", "e\u0301"),
        ([1, 2], [2, 1]),
        ({}, []),
        ({"a": 1}, {"b": 1}),
        ({"x": [1, None]}, {"x": [True, None]}),
        (9007199254740993, 9007199254740992.0),
        (["number", "1", "+0"], 1),
    ],
)
def test_inequality_never_leaks_document(left, right):
    for keyword, value in [("const", right), ("enum", [right])]:
        with pytest.raises(
            ValueError, match=rf"^JSON schema mismatch at the root \({keyword}\)$"
        ):
            checked(left, {keyword: value})


def test_exact_numbers_and_unordered_objects():
    data = PARSE('{"x":-0.0,"a":[1e2,0.50]}', '{"const":{"a":[100,5e-1],"x":0}}')
    assert list(data) == ["x", "a"]
    assert data["a"] == [100.0, 0.5]
    assert checked(1, {"enum": [True, False, 1, 0]}) == 1
    assert checked({"version": 2, "unit": "ms"}, RULE)["version"] == 2
    with pytest.raises(ValueError, match="type"):
        checked({"version": 2.0, "unit": "s"}, RULE)


@pytest.mark.parametrize(
    "token", ["1e-9999", "9007199254740993.0", "0.10000000000000001"]
)
def test_inexact_literals_fail_closed_even_in_composition(token):
    with pytest.raises(ValueError, match="lose precision"):
        PARSE(token, '{"not":{"const":1}}')
    with pytest.raises(ValueError, match="lose precision"):
        PARSE("null", '{"anyOf":[true,{"enum":[' + token + "]}]}")
    assert isinstance(PARSE(token, '{"type":"number"}'), float)


@pytest.mark.parametrize(
    "values",
    [
        [],
        True,
        {},
        "a",
        [1, 1.0],
        [-0.0, 0],
        [None, None],
        [[1], [1.0]],
        [{"a": 1, "b": 2}, {"b": 2.0, "a": 1}],
    ],
)
def test_invalid_enum_rejected_even_if_not_visited(values):
    with pytest.raises(ValueError, match="JSON schema enum"):
        PARSE("invalid", json.dumps({"anyOf": [True, {"enum": values}]}))


def test_reference_and_applicator_siblings_and_opaque_literals():
    schema = {"$defs": {"v": {"enum": [1, 2]}}, "$ref": "#/$defs/v", "const": 2}
    assert checked(2, schema) == 2
    with pytest.raises(ValueError, match="const"):
        checked(1, schema)
    with pytest.raises(ValueError, match="enum"):
        checked(3, {**schema, "const": 3})
    with pytest.raises(ValueError, match="oneOf"):
        checked(2, {"oneOf": [{"const": 2}, {"enum": [2, 3]}]})
    for opaque in [{"$ref": "https://invalid.invalid/"}, {"enum": []}, {"type": 3}]:
        assert checked(opaque, {"const": opaque}) == opaque
    with pytest.raises(ValueError) as exc:
        checked({"version": 2, "unit": "private"}, RULE)
    assert str(exc.value) == 'JSON schema mismatch at "/unit" (enum)'


def test_mismatch_does_not_publish_or_reserve_data():
    with (
        closing(ExecutionDomain(ExecutionLimits(max_total_sequence_units=2))) as domain,
        pytest.raises(ExecutionStopped, match="total sequence"),
        domain.enter(),
    ):
        with pytest.raises(ValueError, match="const"):
            checked("secret", {"const": "other"})
        assert checked("💧", {"const": "💧"}) == "💧"
        checked("a", {"enum": ["a"]})


def test_repeated_large_literals_spend_the_same_work_budget():
    # 126 units for the constant, one root and 39 * (2 + 40 * (2 + 126))
    # leave exactly 115 schema visits out of the 200,000 shared units.
    rule = {
        "$defs": {
            "word": {"const": "w" * 32000},
            "many": {"allOf": [{"$ref": "#/$defs/word"}] * 40},
        },
        "allOf": [{"$ref": "#/$defs/many"}] * 39 + [True] * 115,
    }
    assert checked("w" * 32000, rule) == "w" * 32000
    rule["allOf"].append(True)
    with pytest.raises(ValueError, match="work limit"):
        checked("w" * 32000, rule)


@pytest.mark.parametrize("case", ["valid", "version", "unit", "rounded", "denied"])
def test_governed_literal_admission_on_both_hosts(tmp_path, case):
    if not shutil.which("node"):
        pytest.skip("Node is required for governed host parity")
    document = '{"version":2,"unit":"ms"}'
    schema = json.dumps(RULE)
    if case == "version":
        document = '{"version":1,"unit":"ms"}'
    elif case == "unit":
        document = '{"version":2,"unit":"secret"}'
    elif case == "rounded":
        document = "9007199254740993.0"
        schema = '{"const":9007199254740992}'
    program = (
        'import "thirst::json" as json\n'
        + f'drink data = json.parse_checked({json.dumps(document)}, {json.dumps(schema)})\npour "accepted"\n'
    )
    source = write(tmp_path / "literal.thirsty", program)
    policy = write(
        tmp_path / "literal.tarl", ALLOW if case != "denied" else "when true => DENY\n"
    )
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
            code={"valid": 0, "denied": 2}.get(case, 1),
            output="accepted\n" if case == "valid" else "",
            error={
                "valid": None,
                "denied": "thirst::json",
                "rounded": "lose precision",
                "version": "(const)",
                "unit": "(enum)",
            }[case],
        )


def test_guide_versioned_record(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for governed host parity")
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "#### Pin a record version and its unit\n", 1
    )[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    source = write(tmp_path / "versioned.thirsty", program)
    policy = write(tmp_path / "reader.tarl", ALLOW)
    launch(tmp_path, "build", source, "--policy", policy)
    for host, entry in [("run", source), ("run-js", source.with_suffix(".js"))]:
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reporter",
            output="ms\n",
        )

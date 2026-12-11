"""Portable validation of untrusted JSON records before guest use."""

import json
import shutil
from io import BytesIO, StringIO

import pytest

from utf.thirsty_lang import js_policy
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_js_source_modules import launch, write

SCHEMA = {
    "type": "object",
    "properties": {
        "count": {"type": "integer", "minimum": 0},
        "entries": {
            "type": "array",
            "minItems": 1,
            "maxItems": 2,
            "items": {
                "type": "object",
                "required": ["a/b~c"],
                "properties": {"a/b~c": {"type": ["string", "null"], "maxLength": 1}},
                "additionalProperties": False,
            },
        },
    },
    "required": ["count", "entries"],
    "additionalProperties": False,
}
GOOD = {"count": 9_007_199_254_740_993, "entries": [{"a/b~c": "🌊"}, {"a/b~c": None}]}
ALLOW = (
    'when action == "import" and target == "thirst::json" => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


def checked(value, schema=SCHEMA):
    codec = STDLIB_MODULES["thirst::json"]()
    return codec["parse_checked"](json.dumps(value), json.dumps(schema))


def test_checked_json_preserves_the_validated_payload():
    assert checked(GOOD) == GOOD
    assert checked({"dynamic": [False, 3.5]}, True) == {"dynamic": [False, 3.5]}
    assert checked(
        {"unlisted": 2},
        {"type": "object", "additionalProperties": {"type": "number", "maximum": 2}},
    ) == {"unlisted": 2}
    assert checked({"unlisted": 2}, {"type": "object"}) == {"unlisted": 2}


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ({"count": False}, "type"),
        ({"count": 1.0}, "type"),
        ({"count": -1}, "minimum"),
        ({"x": 1}, "additionalProperties"),
        ({"entries": []}, "minItems"),
        ({"entries": [{}, {}, {}]}, "maxItems"),
        ({"entries": [{}]}, "required"),
        ({"entries": [{"a/b~c": "ab"}]}, "maxLength"),
    ],
)
def test_mismatches_deny_the_whole_record(changes, rule):
    with pytest.raises(ValueError, match=rule):
        checked({**GOOD, **changes})


def test_mismatch_diagnostics_are_escaped_without_document_values():
    with pytest.raises(ValueError) as problem:
        checked({**GOOD, "entries": [{"a/b~c": "private data"}]})
    assert '"/entries/0/a~1b~0c"' in str(problem.value)
    assert "private data" not in str(problem.value)
    with pytest.raises(ValueError) as problem:
        checked(
            {"private input key": "data"},
            {"type": "object", "additionalProperties": {"type": "null"}},
        )
    assert '"/*"' in str(problem.value)
    assert "private input key" not in str(problem.value)


@pytest.mark.parametrize(
    "schema",
    [
        [],
        {},
        {"type": "unknown"},
        {"type": ["number", "number"]},
        {"type": "array", "required": []},
        {"type": "object", "required": ["x", "x"]},
        {"type": "array", "maxItems": True},
        {"type": "number", "minimum": 1, "maximum": 0},
        {"type": "object", "properties": {"unseen": {"$ref": "elsewhere"}}},
        {"type": "object", "additionalProperties": None},
    ],
)
def test_invalid_schemas_are_rejected_before_matching(schema):
    with pytest.raises(ValueError, match="JSON schema"):
        checked({}, schema)


def test_unconstrained_schemas_still_enforce_portable_json_limits():
    codec = STDLIB_MODULES["thirst::json"]()
    parse = codec["parse_checked"]
    for text in ('{"x":0,"x":1}', "1e1000", '"\\ud800"', "[" * 65 + "0" + "]" * 65):
        with pytest.raises(ValueError):
            parse(text, "true")
    with pytest.raises(ValueError, match="depth or node limit"):
        parse("[" + "0," * 99_999 + "0]", "true")
    with pytest.raises(ValueError, match="depth or node limit"):
        parse("[]", '{"type":"array","items":' * 33 + "true" + "}" * 33)
    with pytest.raises(ValueError, match="byte limit"):
        parse("[]", " " * 65_536 + "true")
    with pytest.raises(ValueError, match="byte limit"):
        parse(" " * 1_048_576 + "[]", "true")
    with pytest.raises(ValueError, match="Invalid JSON document") as error:
        parse('{"private input key":1,"private input key":2}', "true")
    assert "private input key" not in str(error.value)
    assert codec["parse"]('{"untyped": 3}') == {"untyped": 3}


def test_private_schema_dispatch_preserves_import_authority_and_error_type():
    request = {
        "op": "json-parse-checked",
        "authority": "reporter",
        "policy": ALLOW,
        "value": json.dumps(GOOD),
        "schema": json.dumps(SCHEMA),
        "effects": [],
    }

    def serve(private=True, **changes):
        stdin = BytesIO(json.dumps({**request, **changes}).encode("ascii"))
        stdout, stderr = BytesIO(), StringIO()
        status = js_policy._serve(stdin, stdout, stderr, private_json=private)
        return status, stdout.getvalue(), stderr.getvalue()

    status, output, error = serve()
    assert (status, error) == (0, "")
    assert json.loads(output)[1][0] == ["count", ["int", str(GOOD["count"])]]
    status, output, error = serve(value="{}")
    assert (status, output) == (js_policy.GUEST_OPERATION_FAILED, b"")
    assert "required" in error
    status, output, error = serve(policy="when true => DENY\n")
    assert (status, output) == (2, b"")
    assert "import thirst::json" in error
    assert serve(private=False)[:2] == (1, b"")


@pytest.mark.parametrize("case", ("valid", "bad-record", "denied-import"))
def test_installed_checked_json_has_host_parity(tmp_path, case):
    if shutil.which("node") is None:
        pytest.skip("Node is required for cross-host schema verification")

    def literal(value):
        # Thirsty uses backslash escapes. Keep Unicode itself in the source text.
        return json.dumps(json.dumps(value, ensure_ascii=False), ensure_ascii=False)

    data = {**GOOD, "count": True} if case == "bad-record" else GOOD
    source = write(
        tmp_path / "checked.thirsty",
        'import "thirst::json" as json\n'
        "glass count(source: String, schema: String) -> Int effects [] {\n"
        '    return json.get(json.parse_checked(source, schema), "count")\n'
        "}\n"
        f"pour count({literal(data)}, {literal(SCHEMA)})\n",
    )
    policy = write(
        tmp_path / "checked.tarl",
        ALLOW if case != "denied-import" else "when true => DENY\n",
    )
    launch(tmp_path, "build", source, "--policy", policy)
    code = {"valid": 0, "bad-record": 1, "denied-import": 2}[case]
    error = {
        "valid": None,
        "bad-record": "JSON schema mismatch",
        "denied-import": "thirst::json",
    }[case]
    expected = f"{GOOD['count']}\n" if case == "valid" else ""
    for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reporter",
            code=code,
            output=expected,
            error=error,
        )


TREE_SCHEMA = {
    "$defs": {
        "v/ä~": {"type": "integer", "minimum": 0},
        "node": {
            "type": "object",
            "required": ["value", "children"],
            "additionalProperties": False,
            "properties": {
                "value": {"$ref": "#/$defs/v~1%C3%A4~0"},
                "children": {"type": "array", "items": {"$ref": "#/$defs/node"}},
            },
        },
    },
    "$ref": "#/$defs/node",
}
TREE_RECORD = {"value": GOOD["count"], "children": [{"value": 8, "children": []}]}


def test_local_definitions_support_forward_and_productive_recursive_references():
    assert checked(TREE_RECORD, TREE_SCHEMA) == TREE_RECORD
    with pytest.raises(ValueError, match=r'"/children/0/value" \(minimum\)'):
        checked({"value": 1, "children": [{"value": -1, "children": []}]}, TREE_SCHEMA)
    assert checked(1, {"$defs": {"": True}, "$ref": "#/$defs/"}) == 1


def test_logical_keywords_and_reference_siblings_apply_on_the_same_value():
    schema = {
        "$defs": {"count": {"type": "integer", "minimum": 0}},
        "$ref": "#/$defs/count",
        "allOf": [{"type": "integer", "maximum": 10}],
        "anyOf": [{"type": "integer", "maximum": 2}, {"type": "integer", "minimum": 8}],
        "oneOf": [{"type": "integer", "maximum": 3}, {"type": "integer", "minimum": 7}],
        "not": {"type": "integer", "minimum": 10},
    }
    assert checked(9, schema) == 9
    for invalid, keyword in ((-1, "minimum"), (5, "anyOf"), (10, "not"), (11, "maximum")):
        with pytest.raises(ValueError, match=keyword):
            checked(invalid, schema)
    with pytest.raises(ValueError, match="oneOf"):
        checked(5, {"oneOf": [{"type": "integer"}, {"type": "number"}]})
    with pytest.raises(ValueError, match="oneOf"):
        checked(5, {"oneOf": [False, False]})


@pytest.mark.parametrize(
    ("schema", "error"),
    [
        ({"$ref": "https://example.invalid/schema"}, "must be local"),
        ({"$ref": "#/properties/secret"}, "root definition"),
        ({"$ref": "#/$defs/no"}, "Unknown JSON schema definition"),
        ({"$ref": "#/$defs/bad~2"}, "reference escape"),
        ({"$ref": "#/$defs/bad%2"}, "reference escape"),
        ({"$ref": "#/$defs/bad%FF"}, "reference encoding"),
        ({"$defs": [], "$ref": "#/$defs/a"}, "must be an object"),
        ({"anyOf": [True, {"allOf": []}]}, "nonempty array"),
        ({"not": 3}, "Boolean or a typed/applicator object"),
        ({"type": "integer", "$defs": {"unused": {"$ref": "#/$defs/unused"}}}, "cycle"),
        (
            {
                "$defs": {"a": {"allOf": [{"$ref": "#/$defs/b"}]}, "b": {"not": {"$ref": "#/$defs/a"}}},
                "$ref": "#/$defs/a",
            },
            "cycle",
        ),
        (
            {"$defs": {"a": {"type": "integer", "$defs": {"nested": True}}}, "$ref": "#/$defs/a"},
            "unsupported",
        ),
    ],
)
def test_invalid_schema_references_are_rejected_before_data(schema, error):
    with pytest.raises(ValueError, match=error):
        checked(None, schema)


def test_resource_failure_is_not_a_recoverable_branch_mismatch():
    definitions = {"d0": True}
    for i in range(1, 21):
        back = {"$ref": f"#/$defs/d{i-1}"}
        definitions[f"d{i}"] = {"allOf": [back, back]}
    bomb = {"$defs": definitions, "not": {"$ref": "#/$defs/d20"}}
    with pytest.raises(ValueError, match="depth or work limit"):
        checked(None, bomb)
    chain = {str(i): {"$ref": f"#/$defs/{i+1}"} for i in range(210)}
    chain["210"] = True
    with pytest.raises(ValueError, match="depth or work limit"):
        checked(None, {"$defs": chain, "$ref": "#/$defs/0"})


def test_composed_schema_runs_under_the_same_pure_contract_on_both_hosts(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for cross-host schema verification")

    def literal(value):
        return json.dumps(json.dumps(value, ensure_ascii=False), ensure_ascii=False)

    schema = {
        "allOf": [{"$ref": TREE_SCHEMA["$ref"]}, {"type": "object"}],
        "$defs": TREE_SCHEMA["$defs"],
    }
    invalid = {"value": -1, "children": []}
    source = write(
        tmp_path / "composed.thirsty",
        'import "thirst::json" as json\n'
        'glass validate(source: String, schema: String) -> Int effects [] {\n'
        '    return json.get(json.parse_checked(source, schema), "value")\n'
        '}\n'
        f'pour validate({literal(TREE_RECORD)}, {literal(schema)})\n'
        f'spillage {{ pour validate({literal(invalid)}, {literal(schema)}) }}\n'
        'error { pour "invalid record" }\n',
    )
    policy = write(tmp_path / "composed.tarl", ALLOW)
    launch(tmp_path, "build", source, "--policy", policy)
    for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path, host, artifact, "--policy", policy, "--authority", "reporter",
            "--timeout-seconds", 45, output=f"{TREE_RECORD['value']}\ninvalid record\n",
        )

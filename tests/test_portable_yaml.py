"""Executable contract for the governed YAML subset, including exact resource stops."""

from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, SEQUENCE_STOP_STATUS
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_function_effect_bounds import compile_program, run_both
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_total_sequence_limit import run_sequences

IMPORT = 'import "thirst::yaml" as y\n'
ALLOW = 'when action == "import" and target == "thirst::yaml" => ALLOW\n'
PRINT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_flat_document_and_json_subset_are_real_values(tmp_path):
    text = (
        IMPORT
        + r"""drink value = y.parse("# configuration\nlabel: 'office'\nenabled: true\nworkers: 9007199254740993\nowner: ~\nscale: -0.0")
drink render = y.dump
pour render(value)
drink rows = y.parse('[{"__proto__":"data","x":[]},false, null]')
pour render(rows)
pour y.parse(render(rows))[0]["__proto__"]
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, text, ALLOW + PRINT + DENY),
        output='{"label": "office", "enabled": true, "workers": 9007199254740993, "owner": null, "scale": -0.0}\n[{"__proto__": "data", "x": []}, false, null]\ndata\n',
    )


@pytest.mark.parametrize(
    ("expr", "expected", "units"),
    [
        ("y.parse('workers: 3')", "{'workers': 3}", 9),
        ("""y.parse('{"workers": 3}')""", "{'workers': 3}", 9),
        ("""y.parse('x: "💧"')""", "{'x': '💧'}", 5),
        ("""y.parse('[{"x":[1,null]}]')""", "[{'x': [1, None]}]", 6),
        ("""y.dump({"workers":3})""", '{"workers": 3}', 14),
        ("""y.dump({"x":"💧"})""", '{"x": "💧"}', 11),
        ("""y.dump("é")""", '"é"', 3),
        ("""y.dump("\\n")""", '"\\n"', 4),
    ],
)
def test_document_cost_and_terminal_priority(tmp_path, expr, expected, units):
    program = (
        IMPORT + "spillage { pour " + expr + ' } error { pour "caught" }\npour "done"\n'
    )
    run_sequences(tmp_path, program, units, output=expected + "\ndone\n")
    run_sequences(tmp_path, program, units - 1, stopped=True)


def test_invalid_data_spends_no_sequence_units_and_remains_recoverable(tmp_path):
    text = IMPORT + r"""import "thirst::collections" as c
spillage { y.parse("x: 1\nx: 2") } error { pour "duplicate" }
spillage { y.parse("x: &alias 1") } error { pour "alias" }
spillage { y.parse("x:\n  y: 2") } error { pour "nested" }
spillage { y.parse("[1e9999]") } error { pour "number" }
spillage { y.dump(c.tuple([])) } error { pour "tuple" }
spillage { y.dump({1:true}) } error { pour "key" }
drink loop = []
push(loop, loop)
spillage { y.dump(loop) } error { pour "cycle" }
pour y.parse("23")
pour size(y.parse("# none"))
"""
    run_sequences(
        tmp_path,
        text,
        0,
        output="duplicate\nalias\nnested\nnumber\ntuple\nkey\ncycle\n23\n0\n",
    )


def test_guide_uses_cumulative_units(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    sample = (
        guide.read_text(encoding="utf8")
        .split("### Portable YAML subset\n", 1)[1]
        .split("~~~thirsty\n", 1)[1]
        .split("~~~", 1)[0]
    )
    manual = guide.with_name("THIRSTY_LANG_UTF_101.md").read_text(encoding="utf8")
    section = manual.split("### Edit a YAML configuration\n", 1)[1]
    assert section.split("```thirsty\n", 1)[1].split("```", 1)[0] == sample
    run_sequences(tmp_path, sample, 23, output='{"workers": 4}\n')
    run_sequences(tmp_path, sample, 22, stopped=True)


def test_yaml_import_requires_yaml_policy(tmp_path):
    src = IMPORT + "pour y.dump(1)\n"
    policy = ALLOW.replace("::yaml", "::json") + PRINT + DENY
    run_both(
        tmp_path,
        *compile_program(tmp_path, src, policy),
        output="",
        code=2,
        error="governance denied",
    )


def test_yaml_limits_input_depth_escaped_output_and_alias_expansion():
    codec = STDLIB_MODULES["thirst::yaml"]()
    parse, dump = codec["parse"], codec["dump"]
    assert parse("#" + "a" * 1048575) == {}
    assert len(dump("é" * 524287).encode("utf-8")) == 1048576
    for item in (
        "#" + "a" * 1048576,
        "[" * 65 + "0" + "]" * 65,
        '["\\ud800"]',
        "[" + "1," * 100000 + "0]",
    ):
        with pytest.raises(ValueError):
            parse(item)
    alias = []
    for _ in range(17):
        alias = [alias, alias]
    for item in ("é" * 524288, "\0" * 174763, "\udfff", 10**4300, alias):
        with pytest.raises(ValueError):
            dump(item)


@pytest.mark.parametrize(
    ("method", "value", "units", "steps"),
    [
        ("parse", "x: 'hi'", 5, 3),
        ("dump", {"x": "💧"}, 11, 4),
        ("parse", '{"x": [1, null]}', 5, 5),
        ("dump", [1, -0.0], 9, 3),
    ],
)
def test_exact_step_and_unit_limit(method, value, units, steps):
    codec = STDLIB_MODULES["thirst::yaml"]()
    with (
        closing(
            ExecutionDomain(
                ExecutionLimits(max_steps=steps, max_total_sequence_units=units)
            )
        ) as d,
        d.enter(),
    ):
        codec[method](value)
        assert d.remaining_steps() == 0
    with (
        closing(
            ExecutionDomain(ExecutionLimits(max_total_sequence_units=units - 1))
        ) as d,
        pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
        d.enter(),
    ):
        codec[method](value)


def test_private_requests_require_correct_module_limits_and_wire():
    def call(op, value, policy=ALLOW + DENY, **fields):
        req = dict(envelope(policy, op), value=value, **fields)
        return exchange(req, private_json=True)

    assert call("yaml-parse", "x: 1")[:2] == (1, b"")
    for bad in (True, None, -1, "10", 1 << 32):
        assert call("yaml-parse", "x: 1", result_units=bad)[:2] == (1, b"")
    assert call("yaml-parse", "x: 1", result_units=2)[:2] == (SEQUENCE_STOP_STATUS, b"")
    assert call("yaml-parse", "x: 1", result_units=3)[0] == 0
    assert call("yaml-dump", ["dict", [["x", "💧"]]], result_units=10)[:2] == (
        SEQUENCE_STOP_STATUS,
        b"",
    )
    assert call("yaml-dump", ["float", "inf"], result_units=100)[:2] == (1, b"")
    assert call("yaml-dump", ["date", "2024-01-01"], result_units=100)[:2] == (1, b"")
    assert call(
        "yaml-dump",
        ["dict", []],
        ALLOW.replace("::yaml", "::json") + DENY,
        result_units=2,
    )[:2] == (2, b"")
    code, data, error = call("yaml-parse", "secret: 1\nsecret: 2", result_units=0)
    assert (code, data) == (GUEST_OPERATION_FAILED, b"")
    assert "secret" not in error


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_output_publication_uses_remaining_allowance_and_real_policy(tmp_path, host):
    src = write(
        tmp_path / "migrate.thirsty",
        IMPORT + """import "thirst::fs" as fs
drink settings = y.parse("workers: 3")
fs.write_file_atomic("saved.yaml", y.dump(settings))
""",
    )
    dest = tmp_path / "saved.yaml"
    permit = 'when action == "write" and target == "thirst::fs.write_file_atomic:saved.yaml" => ALLOW\n'
    for units, grant, status, error in (
        (22, permit, 1, TOTAL_SEQUENCE_LIMIT_ERROR),
        (23, "", 2, "Governance denied"),
        (23, permit, 0, None),
    ):
        dest.write_bytes(b"previous\n")
        policy = write(
            tmp_path / "migrate.tarl",
            ALLOW
            + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
            + grant
            + DENY,
        )
        entry = src
        if host == "run-js":
            launch(tmp_path, "build", src, "--policy", policy)
            entry = src.with_suffix(".js")
        before = set(tmp_path.iterdir())
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "ops",
            "--max-total-sequence-units",
            units,
            code=status,
            output="",
            error=error,
        )
        assert dest.read_bytes() == (b'{"workers": 3}' if not status else b"previous\n")
        assert before == set(tmp_path.iterdir())


@pytest.mark.parametrize(
    "bad", ["secret: 1\nsecret: 2", '{"x":{"secret":1,"secret":2}}']
)
def test_duplicate_keys_keep_private_names_out_of_errors(bad):
    with pytest.raises(ValueError) as err:
        STDLIB_MODULES["thirst::yaml"]()["parse"](bad)
    assert "secret" not in str(err.value)


def test_json_and_yaml_wire_values_remain_distinct(tmp_path):
    source = IMPORT + r"""import "thirst::json" as j
import "thirst::toml" as t
import "thirst::collections" as c
drink values = c.tuple(["é"])
pour j.stringify(values)
spillage { y.dump([values]) } error { pour "tuple" }
drink record = t.parse("date = 2024-01-01")
spillage { y.dump(record) } error { pour "date" }
pour y.dump(["é"])
"""
    policy = 'when action == "import" => ALLOW\n' + PRINT + DENY
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, policy),
        output='["\\u00e9"]\ntuple\ndate\n["é"]\n',
    )


def test_configuration_entry_points_are_scoped():
    from utf.thirsty_lang.js_stdlib import configuration_response, toml_response

    with pytest.raises(ValueError, match="Unknown configuration"):
        configuration_response("yaml-check", "x: 1")
    with pytest.raises(ValueError, match="Unknown TOML"):
        toml_response("yaml-parse", "x: 1")
    assert toml_response("toml-parse", "x = 1") == configuration_response(
        "toml-parse", "x = 1"
    )


@pytest.mark.parametrize(
    "case, required", [("aggregate", 2053), ("surrogate", 5), ("digits", 4101)]
)
def test_yaml_serialization_step_boundary_matches_node(tmp_path, case, required):
    """Both hosts must stop at one fewer step and reject bad data at the exact cost."""
    import json
    import os
    import shutil
    import subprocess
    import sys

    from utf.thirsty_lang import cli, js_host

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the YAML step check")
    if case == "aggregate":
        value = {"a": "x" * 524288, "b": "x" * 524288, "c": 1}
        raw = "[['a','x'.repeat(524288)],['b','x'.repeat(524288)],['c',1n]]"
    elif case == "digits":
        value = {"a": "x" * 1048574, "b": 10, "c": 1}
        raw = "[['a','x'.repeat(1048574)],['b',10n],['c',1n]]"
    else:
        value = {"x": "a" * 300 + "\ud800"}
        raw = r"[['x','a'.repeat(300)+'\ud800']]"
    script = cli._JS_GOVERNED_PRIMITIVES + js_host.host_prelude(ALLOW + DENY, yaml=True)
    script += f"\nconst input = new Map({raw});\n" + """
try { __encodeJson(input, true); }
catch (error) { console.log(JSON.stringify([__isTerminal(error), Number(__steps)])); }
"""
    dump = STDLIB_MODULES["thirst::yaml"]()["dump"]
    for limit, terminal in ((required - 1, True), (required, False)):
        with closing(ExecutionDomain(ExecutionLimits(max_steps=limit))) as domain:
            if terminal:
                with (
                    pytest.raises(ExecutionStopped, match="step limit exceeded"),
                    domain.enter(),
                ):
                    dump(value)
            else:
                with domain.enter():
                    with pytest.raises(
                        ValueError, match="1 MiB|invalid Unicode scalar"
                    ):
                        dump(value)
                    assert domain.remaining_steps() == 0
        result = subprocess.run(
            [node, "--input-type=commonjs", "-"],
            input=script,
            capture_output=True,
            cwd=tmp_path,
            encoding="utf8",
            env={
                **os.environ,
                "THIRSTY_JS_PYTHON": sys.executable,
                "THIRSTY_JS_AUTHORITY": "test",
                "THIRSTY_JS_MAX_STEPS": str(limit),
            },
            timeout=60,
            check=True,
        )
        assert json.loads(result.stdout) == [terminal, required]

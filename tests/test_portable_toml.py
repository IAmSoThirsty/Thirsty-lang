"""Governed TOML configuration programs on the reference and Node hosts."""

import json
from contextlib import closing
from datetime import UTC, date
from decimal import Decimal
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

IMPORT = 'import "thirst::toml" as t\n'
ALLOW = 'when action == "import" and target == "thirst::toml" => ALLOW\n'
PRINT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_config_roundtrip_preserves_tables_arrays_types_and_order(tmp_path):
    config = """"a.b" = "on"
enabled = true
ports = [9007199254740993, 0x2a]
ratio = -0.0
[api]
"__proto__" = "safe"
[[api.nodes]]
name = "north"
[[api.nodes]]
name = "south"
"""
    text = (
        IMPORT + f"drink doc = t.parse({json.dumps(config)})\n" + """drink save = t.dump
drink copy = t.parse(save(doc))
pour copy["a.b"]
pour copy["enabled"]
pour copy["ports"]
pour copy["ratio"]
pour copy["api"]["__proto__"]
pour copy["api"]["nodes"][1]["name"]
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, text, ALLOW + PRINT + DENY),
        output="on\nTrue\n[9007199254740993, 42]\n-0.0\nsafe\nsouth\n",
    )


@pytest.mark.parametrize(
    ("expr", "units", "n"),
    [
        ("t.parse('x = 1')", 3, 1),
        ("""t.parse('"💧" = ["💧", 3]')""", 8, 1),
        ("t.parse('[a.b]\\nc = [1,2]')", 11, 1),
        ("""t.dump({"x": "💧"})""", 8, 7),
        ("""t.dump({"x": [1, 2]})""", 10, 10),
    ],
)
def test_cost_is_exact_and_terminal(tmp_path, expr, units, n):
    text = (
        IMPORT
        + f'spillage {{ pour size({expr}) }} error {{ pour "caught" }}\npour "continued"\n'
    )
    run_sequences(tmp_path, text, units, output=f"{n}\ncontinued\n")
    run_sequences(tmp_path, text, units - 1, stopped=True)


def test_malformed_documents_and_unsupported_values_are_recoverable(tmp_path):
    text = IMPORT + r"""import "thirst::collections" as c
spillage { t.parse("x=1\nx=2") } error { pour "duplicate" }
spillage { t.parse("x=[1") } error { pour "syntax" }
spillage { t.dump([1]) } error { pour "root" }
spillage { t.dump({1: true}) } error { pour "key" }
spillage { t.dump({"x": c.tuple([])}) } error { pour "tuple" }
drink loop = []
push(loop, loop)
spillage { t.dump({"a": loop}) } error { pour "cycle" }
pour size(t.parse("# empty"))
pour size(t.dump({}))
"""
    run_sequences(
        tmp_path, text, 0, output="duplicate\nsyntax\nroot\nkey\ntuple\ncycle\n0\n0\n"
    )


def test_calendar_scalars_and_special_numbers_survive_wire(tmp_path):
    text = (
        IMPORT
        + r"""drink a = t.parse("day = 2024-02-29\nat = 07:08:09.040\nlocal = 2024-02-29T12:00:00\nz = 2024-02-29T12:00:00+02:00\nvalues = [inf, -inf, nan]")
drink b = t.parse(t.dump(a))
pour b["day"]
pour b["at"]
pour b["local"]
pour b["z"]
pour b["values"]
pour a["day"] == b["day"]
pour a["z"] == t.parse("z=2024-02-29T10:00:00Z")["z"]
pour b["day"] == "2024-02-29"
pour t.dump(b)
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, text),
        output="""2024-02-29
07:08:09.040000
2024-02-29 12:00:00
2024-02-29 12:00:00+02:00
[inf, -inf, nan]
True
True
False
day = 2024-02-29
at = 07:08:09.040000
local = 2024-02-29T12:00:00
z = 2024-02-29T12:00:00+02:00
values = [inf, -inf, nan]
""",
    )


def test_calendar_does_not_become_a_string_or_escape_to_json(tmp_path):
    text = IMPORT + r"""import "thirst::json" as j
drink a = t.parse("d=2026-01-02")
spillage { pour j.stringify(a) } error { pour "refused" }
pour j.stringify({"ok": true})
"""
    run_both(
        tmp_path, *compile_program(tmp_path, text), output='refused\n{"ok": true}\n'
    )


def test_deny_before_stdout(tmp_path):
    run_both(
        tmp_path,
        *compile_program(tmp_path, IMPORT + "pour t.dump({})\n", PRINT + DENY),
        code=2,
        error="Governance denied",
        output="",
    )


def test_parse_preserves_native_numeric_hook_and_escapes_delete():
    t = STDLIB_MODULES["thirst::toml"]()
    expected = {"a\x7f": "x\x7f", "day": date(2024, 2, 29)}
    assert t["parse"](t["dump"](expected)) == expected
    assert t["parse"]("a=0.100", parse_float=Decimal) == {"a": Decimal("0.100")}


def test_broker_requires_cap_import_and_valid_tags():
    def parse(policy, **extras):
        return exchange(
            dict(envelope(policy, "toml-parse"), value="x = 1", **extras),
            private_json=True,
        )

    assert parse(ALLOW + DENY)[:2] == (1, b"")
    for bad in (True, -1, 10**12, "3", None):
        assert parse(ALLOW + DENY, result_units=bad)[:2] == (1, b"")
    assert parse(DENY, result_units=3)[:2] == (2, b"")
    assert parse(ALLOW + DENY, result_units=2)[:2] == (SEQUENCE_STOP_STATUS, b"")
    status, data, _ = parse(ALLOW + DENY, result_units=3)
    assert status == 0 and json.loads(data) == ["dict", [["x", ["int", "1"]]]]
    for bad_wire in (
        ["int", "1.0"],
        ["date", "2023-02-29"],
        ["dict", [["a", True], ["a", False]]],
    ):
        req = dict(
            envelope(ALLOW + DENY, "toml-dump"), value=bad_wire, result_units=100
        )
        assert exchange(req, private_json=True)[:2] == (1, b"")
    req = dict(envelope(ALLOW + DENY, "toml-parse"), value="secret = [", result_units=0)
    status, data, message = exchange(req, private_json=True)
    assert (status, data) == (GUEST_OPERATION_FAILED, b"")
    assert "secret" not in message
    assert exchange(req)[:2] == (1, b"")


def test_run_budget_is_shared_and_invalid_values_do_not_consume_it():
    t = STDLIB_MODULES["thirst::toml"]()
    with closing(
        ExecutionDomain(ExecutionLimits(max_total_sequence_units=8))
    ) as domain:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            assert t["parse"]("x=1") == {"x": 1}
            with pytest.raises(ValueError):
                t["parse"]("x=1\nx=2")
            with pytest.raises(TypeError):
                t["dump"]({"x": None})
            assert t["dump"]({"x": 2}) == "x = 2"
            t["parse"]("x=2")


@pytest.mark.parametrize(
    ("operation", "value", "steps"),
    [
        ("parse", "x=1", 3),
        ("dump", {"x": 1}, 3),
        ("parse", "x='" + ("z" * 253) + "'", 4),
        ("dump", {"x": "z" * 257}, 5),
    ],
)
def test_exact_input_and_traversal_steps(operation, value, steps):
    f = STDLIB_MODULES["thirst::toml"]()[operation]
    with (
        closing(ExecutionDomain(ExecutionLimits(max_steps=steps))) as domain,
        pytest.raises(ExecutionStopped, match="step limit exceeded"),
        domain.enter(),
    ):
        f(value)
        assert domain.remaining_steps() == 0
        f(value)


def test_toml_dimensions_and_output_expansion_are_bounded():
    t = STDLIB_MODULES["thirst::toml"]()
    for value in [
        "#" + "a" * 1048576,
        "#" + "💧" * 262144,
        "x='\ud800'",
        "x=" + "[" * 65 + "1" + "]" * 65,
        "x=[" + "1," * 100000 + "]",
    ]:
        with pytest.raises(ValueError):
            t["parse"](value)
    assert t["parse"]("#" + "a" * 1048575) == {}
    assert len(t["dump"]({"x": "a" * (1048576 - 6)})) == 1048576
    for value in (
        {"x": "💧" * 262144},
        {"x": "\0" * 180000},
        {"parent" * 3000: {str(i): {} for i in range(100)}},
        {"n": 10**4300},
    ):
        with pytest.raises(ValueError):
            t["dump"](value)
    repeated = []
    for _ in range(17):
        repeated = [repeated, repeated]
    with pytest.raises(ValueError, match="node limit"):
        t["dump"]({"x": repeated})
    cyclic = {}
    cyclic["self"] = cyclic
    with pytest.raises(ValueError, match="Cyclic"):
        t["dump"](cyclic)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_config_publication_requires_both_budget_and_permission(tmp_path, host):
    source = write(
        tmp_path / "config.thirsty",
        IMPORT + """import "thirst::fs" as fs
spillage {
    drink config = t.parse("port = 8080")
    config["port"] = 8081
    fs.write_file_atomic("service.toml", t.dump(config))
    pour "saved"
} error { pour "caught" }
""",
    )
    dest = tmp_path / "service.toml"
    permit = 'when action == "write" and target == "thirst::fs.write_file_atomic:service.toml" => ALLOW\n'
    rules = (
        ALLOW + PRINT + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
    )
    for units, grant, code, error in (
        (16, permit, 1, TOTAL_SEQUENCE_LIMIT_ERROR),
        (17, "", 2, "Governance denied"),
        (17, permit, 0, None),
    ):
        dest.write_bytes(b"prior\n")
        policy = write(tmp_path / "config.tarl", rules + grant + DENY)
        entry = source
        if host == "run-js":
            launch(tmp_path, "build", source, "--policy", policy)
            entry = source.with_suffix(".js")
        before = set(tmp_path.iterdir())
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reviewer",
            "--max-total-sequence-units",
            units,
            code=code,
            error=error,
            output="saved\n" if code == 0 else "",
        )
        assert dest.read_bytes() == (b"port = 8081" if code == 0 else b"prior\n")
        assert set(tmp_path.iterdir()) == before


def test_guide_and_manual_configuration_example(tmp_path):
    docs = Path(__file__).resolve().parents[1] / "docs"
    examples = []
    for name, title, fence in (
        ("GENERAL_PURPOSE_LANGUAGE.md", "Portable TOML configuration", "~~~"),
        ("THIRSTY_LANG_UTF_101.md", "Edit a TOML configuration", chr(96) * 3),
    ):
        section = (docs / name).read_text(encoding="utf8").split(f"### {title}\n", 1)[1]
        examples.append(section.split(fence + "thirsty\n", 1)[1].split(fence, 1)[0])
    assert examples[0] == examples[1]
    run_sequences(tmp_path, examples[0], 17, output="port = 8081\n")
    run_sequences(tmp_path, examples[0], 16, stopped=True)


def test_temporal_wire_tags_cannot_cross_to_json():
    for tag, value in [("date", "2024-02-29"), ("float", "nan"), ("float", "inf")]:
        req = dict(
            envelope("when true => ALLOW\n", "json-stringify"),
            value=[tag, value],
            result_units=100,
        )
        assert exchange(req, private_json=True)[:2] == (1, b"")


def test_dump_must_use_toml_authority_even_with_json_permission():
    req = dict(
        envelope(
            'when action == "import" and target == "thirst::json" => ALLOW\n' + DENY,
            "toml-dump",
        ),
        value=["dict", []],
        result_units=0,
    )
    assert exchange(req, private_json=True)[:2] == (2, b"")


def test_calendar_display_in_arrays_preserves_order_and_retains_precision(tmp_path):
    program = (
        IMPORT
        + """drink cfg = t.parse("dates = [2000-02-29, 07:01:02, 2001-01-01T02:03:04]")
pour cfg["dates"]
pour cfg["dates"][0] == cfg["dates"][2]
"""
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, program),
        output="[datetime.date(2000, 2, 29), datetime.time(7, 1, 2), datetime.datetime(2001, 1, 1, 2, 3, 4)]\nFalse\n",
    )


def test_repeated_config_and_deserialization_share_one_allowance(tmp_path):
    program = IMPORT + r"""drink parsed = t.parse("x = 'abc'")
spillage { t.parse("k=0\nk=1") } error { pour "bad input" }
pour t.dump(parsed)
"""
    run_sequences(tmp_path, program, 15, output='bad input\nx = "abc"\n')
    run_sequences(tmp_path, program, 14, stopped=True, output="bad input\n")


def test_nested_keys_are_bounded_without_counting_comments_or_strings():
    parser = STDLIB_MODULES["thirst::toml"]()["parse"]
    dotted = "a." * 63 + "z"
    assert parser(dotted + "=1")["a"]
    for prefix in ("", "[", "[["):
        suffix = {"": "=1", "[": "]", "[[": "]]"}[prefix]
        with pytest.raises(ValueError, match="depth limit"):
            parser(prefix + "a." * 10000 + "z" + suffix)
    dots = "." * 200
    text = f'# {dots}\n"{dots}" = "{dots}"\n'
    text += f'key="""first\n# {dots}\nlast"""\n'
    text += "array=[" + ",".join(["1.0"] * 100) + "]\n"
    text += f"literal = '{dots}'\n"
    result = parser(text)
    assert result[dots] == result["literal"] == dots
    assert result["array"] == [1.0] * 100
    assert dots in result["key"]


def test_invalid_calendar_wire_and_unrepresentable_native_times_are_refused():
    from datetime import time

    codec = STDLIB_MODULES["thirst::toml"]()
    with pytest.raises(ValueError):
        codec["dump"]({"clock": time(tzinfo=UTC)})
    for tag, value in (
        ("time", "10:30:00+00:00"),
        ("datetime", "2024-02-30T12:00:00"),
        ("date", "2024-01-01T00:00:00"),
    ):
        req = dict(
            envelope(ALLOW + DENY, "toml-dump"),
            value=["dict", [["a", [tag, value]]]],
            result_units=100,
        )
        assert exchange(req, private_json=True)[:2] == (1, b"")


@pytest.mark.parametrize(
    ("key", "required"),
    [("aggregate", 4101), ("digits", 4101), ("wide", 3), ("invalid", 3)],
)
def test_dump_rejection_and_terminal_priority_match(tmp_path, key, required):
    """Validate a whole field, charge scans, then spend its raw byte count."""
    import os
    import shutil
    import subprocess
    import sys

    from utf.thirsty_lang import cli, js_host

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the TOML step check")
    if key == "aggregate":
        doc = {"a": "x" * 524288, "b": "x" * 524288, "c": 1}
        raw = "[['a','x'.repeat(524288)],['b','x'.repeat(524288)],['c',1n]]"
    elif key == "digits":
        doc = {"a": "x" * 1048574, "b": 10, "c": 1}
        raw = "[['a','x'.repeat(1048574)],['b',10n],['c',1n]]"
    elif key == "wide":
        doc = {"x": "💧" * 262145}
        raw = "[['x','💧'.repeat(262145)]]"
    else:
        doc = {"x": " " * 300 + "\ud800"}
        raw = r"[['x',' '.repeat(300)+'\ud800']]"
    dump = STDLIB_MODULES["thirst::toml"]()["dump"]
    script = cli._JS_GOVERNED_PRIMITIVES + js_host.host_prelude(ALLOW + DENY, toml=True)
    script += f"\nconst input = new Map({raw});\n" + r"""
try { __tomlWire(input); }
catch (error) { console.log(JSON.stringify([__isTerminal(error), Number(__steps)])); }
"""
    for cap, terminal in ((required - 1, True), (required, False)):
        with closing(ExecutionDomain(ExecutionLimits(max_steps=cap))) as domain:
            if terminal:
                with (
                    pytest.raises(ExecutionStopped, match="step limit exceeded"),
                    domain.enter(),
                ):
                    dump(doc)
            else:
                with domain.enter():
                    with pytest.raises(
                        ValueError, match="byte limit|invalid Unicode scalar"
                    ):
                        dump(doc)
                    assert domain.remaining_steps() == 0
        result = subprocess.run(
            [node, "--input-type=commonjs", "-"],
            cwd=tmp_path,
            input=script,
            capture_output=True,
            encoding="utf8",
            env={
                **os.environ,
                "THIRSTY_JS_PYTHON": sys.executable,
                "THIRSTY_JS_AUTHORITY": "reviewer",
                "THIRSTY_JS_MAX_STEPS": str(cap),
            },
            timeout=60,
            check=True,
        )
        assert json.loads(result.stdout) == [terminal, required]

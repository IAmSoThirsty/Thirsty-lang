"""Exact JSON resource limits at the reference, private broker and Node boundaries."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang import cli, js_host
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, SEQUENCE_STOP_STATUS
from utf.thirsty_lang.json_schema import (
    JSON_MAX_NODES,
    JSON_MAX_RESULT_UNITS,
    JSON_TEXT_LIMIT,
)
from utf.thirsty_lang.module_system import _make_json_module

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_total_sequence_limit import run_sequences

JSON_IMPORT = 'import "thirst::json" as j\n'
ALLOW_JSON = 'when action == "import" and target == "thirst::json" => ALLOW\n'
DENY = "when true => DENY\n"


@pytest.mark.parametrize(
    ("expr", "units", "size"),
    [
        ("""j.parse('["abc"]')""", 4, 1),
        ("""j.parse_checked('["abc"]','{"type":"array"}')""", 4, 1),
        ("""j.parse('{"💧":["💧",null]}')""", 8, 1),
        ("""j.parse('{"":0}')""", 2, 1),
        ("""j.parse('"💧"')""", 2, 1),
        ('j.stringify(["abc"])', 7, 7),
        ('j.stringify(["💧"])', 16, 16),
    ],
)
def test_terminal_stop_and_exact_allowance(tmp_path, expr, units, size):
    program = (
        JSON_IMPORT + f"""spillage {{ pour size({expr}) }} error {{ pour "caught" }}
pour "continued"
"""
    )
    run_sequences(tmp_path, program, units, output=f"{size}\ncontinued\n")
    run_sequences(tmp_path, program, units - 1, stopped=True)


def test_zero_budget_allows_empty_results_and_validation_errors(tmp_path):
    program = (
        JSON_IMPORT
        + r"""spillage { j.parse('{"a":0,"a":1}') } error { pour "duplicate" }
spillage { j.parse_checked('["x"]','false') } error { pour "rejected" }
spillage { j.parse_checked('["x"]','bad') } error { pour "schema" }
pour size(j.parse('""'))
pour size(j.parse('[]'))
pour size(j.parse_checked('{}','{"type":"object"}'))
pour j.parse('42')
"""
    )
    run_sequences(
        tmp_path, program, 0, output="duplicate\nrejected\nschema\n0\n0\n0\n42\n"
    )


def test_rejected_schema_neither_charges_nor_refunds_prior_work(tmp_path):
    source = JSON_IMPORT + """drink earlier = "a" + "b"
spillage { j.parse_checked('["large"]', 'false') } error {
    pour size(j.parse('["abc"]'))
}
"""
    run_sequences(tmp_path, source, 6, output="1\n")
    run_sequences(tmp_path, source, 5, stopped=True)


def guide_program():
    path = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = path.read_text(encoding="utf8").split("### JSON result costs\n", 1)[1]
    return section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]


def test_guide_shares_one_budget_across_checked_input_and_output(tmp_path):
    source = guide_program()
    run_sequences(tmp_path, source, 21, output='{"k": ["a", 2]}\n')
    run_sequences(tmp_path, source, 20, stopped=True)


@pytest.mark.parametrize(
    ("operation", "args", "units", "steps"),
    [
        ("parse", ('["abc"]',), 4, 3),
        ("parse_checked", ('["abc"]', '{"type":"array"}'), 4, 4),
        ("parse", (r'{"\ud83d\udca7":[null,"\u00e9"]}',), 7, 5),
        ("parse", ('"' + "💧" * 254 + '"',), 508, 2),
        ("parse", ('"' + "💧" * 255 + '"',), 510, 3),
        ("parse", ('{"q":{"k":true}}',), 6, 4),
        ("stringify", (["💧"],), 16, 3),
        ("stringify", ({"k": ["a", 2]},), 15, 6),
        ("stringify", ("x" * 257,), 259, 3),
        ("stringify", (None,), 4, 1),
    ],
)
def test_exact_steps_and_units_per_fresh_run(operation, args, units, steps):
    f = _make_json_module()[operation]
    expected = json.dumps(args[0]) if operation == "stringify" else json.loads(args[0])
    limits = ExecutionLimits(max_total_sequence_units=units, max_steps=steps)
    with closing(ExecutionDomain(limits)) as domain:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            assert f(*args) == expected
            assert domain.remaining_steps() == 0
            charge_sequence_result(1)
        with domain.enter():
            assert f(*args) == expected


def test_exact_escaped_width_including_aliases_and_tuple_conversion():
    shared = [
        "".join(map(chr, range(256))),
        "💧",
        "e\u0301",
        True,
        None,
        -0.0,
        1.25e-20,
        2**80,
    ]
    data = ({"first": shared}, {"again": shared})
    expected = json.dumps(data)
    stringify = _make_json_module()["stringify"]
    with closing(
        ExecutionDomain(ExecutionLimits(max_total_sequence_units=len(expected)))
    ) as d:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            d.enter(),
        ):
            assert stringify(data) == expected
            charge_sequence_result(1)
    with closing(
        ExecutionDomain(ExecutionLimits(max_total_sequence_units=len(expected) - 1))
    ) as d:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            d.enter(),
        ):
            stringify(data)


def test_malformed_values_and_cycles_remain_catchable_at_zero():
    codec = _make_json_module()
    cycle = []
    cycle.append(cycle)
    with (
        closing(ExecutionDomain(ExecutionLimits(max_total_sequence_units=0))) as d,
        d.enter(),
    ):
        for text in (
            '["a",',
            r'["\ud800"]',
            r'{"\udfff": 0}',
            "[NaN]",
            '{"a":1,"a":2}',
        ):
            with pytest.raises(ValueError):
                codec["parse"](text)
        for item in (
            cycle,
            "\ud800",
            {"\udfff": 1},
            float("inf"),
            10**4300,
            ["\x00" * 180_000],
        ):
            with pytest.raises(ValueError):
                codec["stringify"](item)
        with pytest.raises(TypeError, match="keys"):
            codec["stringify"]({42: True})
        assert codec["parse_checked"]("null", "true") is None


def run_json_probe(tmp_path, steps, probe):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the private JSON host")
    script = cli._JS_GOVERNED_PRIMITIVES + js_host.host_prelude(ALLOW_JSON + DENY)
    result = subprocess.run(
        [node, "--input-type=commonjs", "-"],
        input=script + probe,
        cwd=tmp_path,
        encoding="utf8",
        capture_output=True,
        timeout=60,
        env={
            **os.environ,
            "THIRSTY_JS_PYTHON": sys.executable,
            "THIRSTY_JS_AUTHORITY": "reviewer",
            "THIRSTY_JS_MAX_STEPS": str(steps),
        },
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_invalid_json_input_rejected_before_steps_on_both_hosts(tmp_path):
    oversized = '"' + "💧" * 262_144 + '"'
    malformed = " " * 256 + "\ud800"
    codec = _make_json_module()
    with closing(ExecutionDomain(ExecutionLimits(max_steps=1))) as d, d.enter():
        for text, reason in [
            (oversized, "byte limit"),
            (malformed, "invalid Unicode scalar"),
        ]:
            with pytest.raises(ValueError, match=reason):
                codec["parse"](text)
            with pytest.raises(ValueError, match=reason):
                codec["parse_checked"](text, "true")
            assert d.remaining_steps() == 1
        with pytest.raises(ValueError, match="byte limit"):
            codec["parse_checked"]("0", oversized)
        assert d.remaining_steps() == 0

    probe = r"""
const check = require('node:assert/strict');
const codec = __json();
const oversized = '"' + '💧'.repeat(262144) + '"';
const malformed = ' '.repeat(256) + '\ud800';
for (const [text, reason] of [[oversized, 'byte limit'], [malformed, 'invalid Unicode scalar']]) {
  const rejected = e => !__isTerminal(e) && e.message.includes(reason);
  check.throws(() => codec.get('parse')(text), rejected);
  check.throws(() => codec.get('parse_checked')(text, 'true'), rejected);
  check.equal(__steps, 0n);
}
check.throws(() => codec.get('parse_checked')('0', oversized),
             e => !__isTerminal(e) && e.message.includes('byte limit'));
check.equal(__steps, 1n);
"""
    assert run_json_probe(tmp_path, 1, probe) == ""


@pytest.mark.parametrize(
    ("steps", "terminal"), [(705, True), (706, True), (707, False)]
)
def test_step_stop_precedes_escaped_size_failure_on_both_hosts(
    tmp_path, steps, terminal
):
    # The first string occupies 704 scan blocks and escapes to 1,080,000 bytes.
    # The final integer is the 707th step, before the complete size check.
    with closing(ExecutionDomain(ExecutionLimits(max_steps=steps))) as domain:
        if terminal:
            with (
                pytest.raises(ExecutionStopped, match="step limit exceeded"),
                domain.enter(),
            ):
                _make_json_module()["stringify"](["\x00" * 180_000, 0])
        else:
            with domain.enter(), pytest.raises(ValueError, match="1 MiB"):
                _make_json_module()["stringify"](["\x00" * 180_000, 0])

    probe = r"""
try {
  __json().get('stringify')(['\0'.repeat(180000), 0n]);
  throw new Error('unexpected JSON success');
} catch (error) {
  if (__isTerminal(error) && error.executionStop && error.message.includes('step limit exceeded')) {
    console.log('stopped');
  } else if (!__isTerminal(error) && error.message.includes('1 MiB')) {
    console.log('caught');
  } else throw error;
}
"""
    assert run_json_probe(tmp_path, steps, probe) == (
        "stopped\n" if terminal else "caught\n"
    )


def test_repeated_large_input_is_bounded_before_a_second_scan():
    value = "💧" * (JSON_TEXT_LIMIT // 4 + 1)
    steps = 3 + (len(value) + 255) // 256
    with closing(ExecutionDomain(ExecutionLimits(max_steps=steps))) as d, d.enter():
        with pytest.raises(ValueError, match="1 MiB"):
            _make_json_module()["stringify"]([value, value])
        assert d.remaining_steps() == 0


def test_portable_byte_depth_and_node_limits():
    codec = _make_json_module()
    s = "x" * (JSON_TEXT_LIMIT - 2)
    assert codec["parse"](codec["stringify"](s)) == s
    with pytest.raises(ValueError, match="byte limit"):
        codec["parse"](json.dumps(s + "x"))
    with pytest.raises(ValueError, match="1 MiB"):
        codec["stringify"](s + "x")
    last = "[" * 64 + "0" + "]" * 64
    assert codec["stringify"](codec["parse"](last)) == last
    with pytest.raises(ValueError, match="depth"):
        codec["parse"]("[" + last + "]")
    with pytest.raises(ValueError, match="depth"):
        codec["stringify"]([codec["parse"](last)])
    full = [0] * (JSON_MAX_NODES - 1)
    assert codec["parse"](codec["stringify"](full)) == full
    full.append(0)
    with pytest.raises(ValueError, match="node"):
        codec["parse"](json.dumps(full))
    with pytest.raises(ValueError, match="node"):
        codec["stringify"](full)


@pytest.mark.parametrize(
    ("op", "value", "options", "cost", "expected"),
    [
        ("json-parse", '["abc"]', {}, 4, ["list", ["abc"]]),
        (
            "json-parse-checked",
            '["abc"]',
            {"schema": '{"type":"array"}'},
            4,
            ["list", ["abc"]],
        ),
        ("json-stringify", ["list", ["abc"]], {}, 7, '["abc"]'),
    ],
)
def test_broker_denies_before_operation_and_stops_before_encoding_reply(
    op, value, options, cost, expected
):
    request = dict(envelope(ALLOW_JSON + DENY, op), value=value, **options)
    status, reply, err = exchange(
        dict(request, result_units=cost - 1), private_json=True
    )
    assert (status, reply) == (SEQUENCE_STOP_STATUS, b"")
    assert TOTAL_SEQUENCE_LIMIT_ERROR in err
    for limits in ({}, {"result_units": cost}, {"result_units": JSON_MAX_RESULT_UNITS}):
        status, reply, err = exchange(dict(request, **limits), private_json=True)
        assert (status, json.loads(reply), err) == (0, expected, "")
    status, reply, err = exchange(
        dict(request, result_units=0, policy=DENY), private_json=True
    )
    assert (status, reply) == (2, b"")
    assert "import" in err and TOTAL_SEQUENCE_LIMIT_ERROR not in err


@pytest.mark.parametrize(
    "limit", [-1, True, False, None, "0", 1.5, JSON_MAX_RESULT_UNITS + 1]
)
def test_broker_requires_a_nonnegative_bounded_integer(limit):
    request = dict(
        envelope(ALLOW_JSON + DENY, "json-parse"), value="[]", result_units=limit
    )
    assert exchange(request, private_json=True) == (
        1,
        b"",
        "Invalid governed Node broker setup\n",
    )


def test_broker_distinguishes_schema_failure_from_protocol_failure():
    request = dict(
        envelope(ALLOW_JSON + DENY, "json-parse-checked"),
        value='["abc"]',
        schema="false",
        result_units=0,
    )
    assert exchange(request, private_json=True)[:2] == (GUEST_OPERATION_FAILED, b"")
    invalid = dict(
        envelope(ALLOW_JSON + DENY, "json-stringify"),
        value=["int", "1.0"],
        result_units=0,
    )
    assert exchange(invalid, private_json=True)[:2] == (1, b"")


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_json_report_requires_budget_and_write_permission(tmp_path, host):
    source = write(
        tmp_path / "report.thirsty",
        JSON_IMPORT + r"""import "thirst::fs" as fs
spillage {
    drink rows = j.parse_checked('{"k":["a",2]}','{"type":"object"}')
    fs.write_file_atomic("report.json", j.stringify(rows))
    pour "published"
} error { pour "caught" }
""",
    )
    permit = 'when action == "write" and target == "thirst::fs.write_file_atomic:report.json" => ALLOW\n'
    imports = (
        ALLOW_JSON + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
    )
    report = tmp_path / "report.json"
    for units, grant, code, error in (
        (20, permit, 1, TOTAL_SEQUENCE_LIMIT_ERROR),
        (21, "", 2, "Governance denied"),
        (21, permit, 0, None),
    ):
        report.write_bytes(b"prior report\n")
        policy = write(
            tmp_path / "report.tarl",
            imports
            + 'when action == "write" and target == "stdout" => ALLOW\n'
            + grant
            + DENY,
        )
        entry = source
        if host == "run-js":
            launch(tmp_path, "build", source, "--policy", policy)
            entry = source.with_suffix(".js")
        names = set(tmp_path.iterdir())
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
            output="published\n" if code == 0 else "",
        )
        assert report.read_bytes() == (
            b'{"k": ["a", 2]}' if code == 0 else b"prior report\n"
        )
        assert set(tmp_path.iterdir()) == names

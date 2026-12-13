"""Ordinary guest stdout must fit before it can reach either host's sink."""

import json
import math
import sys

import pytest

from utf.thirsty_lang.execution import ExecutionLimits, ExecutionStopped
from utf.thirsty_lang.interpreter import Interpreter

from .test_execution_limits import parse
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch
from .test_stdout_budget import ALLOW_STDOUT, DENY, LIMIT_ERROR, prepare
from .test_stdout_receipts import inspect

COLLECTIONS = 'when action == "import" and target == "thirst::collections" => ALLOW\n'
POLICY = COLLECTIONS + ALLOW_STDOUT + DENY


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_guest_records_are_portable_and_do_not_reveal_host_internals(tmp_path, host):
    source = """struct Row { name: String
count: Int }
glass identify(n: Int) -> Int { return n }
drink row = new Row("water", 4)
pour row
pour [row, row]
pour identify
pour [identify, identify]
pour Row
"""
    args = prepare(tmp_path, host, source, POLICY)
    row = "Row(name='water', count=4)"
    expected = (
        f"{row}\n[{row}, {row}]\n<callable>\n[<callable>, <callable>]\n<callable>\n"
    )
    launch(tmp_path, *args, "--max-stdout-bytes", len(expected), output=expected)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_cycles_are_local_to_the_active_path(tmp_path, host):
    source = """struct Link { child: Any }
drink head = new Link(none)
head.child = head
pour head
drink tail = new Link(none)
tail.child = [head, tail, head]
pour tail
"""
    args = prepare(tmp_path, host, source, POLICY)
    head = "Link(child=Link(...))"
    expected = f"{head}\nLink(child=[{head}, Link(...), {head}])\n"
    launch(tmp_path, *args, "--max-stdout-bytes", len(expected), output=expected)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_canonical_escaped_record_and_its_receipt(tmp_path, host):
    source = r"""import "thirst::collections" as c
drink item = {"label": "it's 💧\n"}
drink bad: Result[Int, String] = result err("é")
pour "first"
pour [item, c.tuple([item]), c.set([3, 1, 3]), c.bytes([39, 0, 255]), bad, true, none]
"""
    item = repr({"label": "it's 💧\n"})
    expected = (
        "first\n"
        f"[{item}, ({item},), set([3, 1]), {bytes([39, 0, 255])!r}, "
        "result err('é'), True, None]\n"
    )
    guest = tmp_path / "guest"
    args = prepare(guest, host, source, POLICY)
    exact = len(expected.encode())
    launch(guest, *args, "--max-stdout-bytes", exact, output=expected)
    db = tmp_path / "journal.sqlite3"
    launch(
        guest,
        *args,
        "--max-stdout-bytes",
        exact - 1,
        "--audit-db",
        db,
        "--require-audit",
        code=1,
        output="first\n",
        error=LIMIT_ERROR,
    )
    report = inspect(db)
    assert report["valid"]
    outcomes = [receipt["outcome"] for receipt in report["receipts"]]
    assert outcomes.count("flushed") == 1
    assert set(outcomes) <= {"flushed", "not_dispatched"}


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_oversize_shared_text_stops_before_exhausting_steps(tmp_path, host):
    source = """import "thirst::collections" as c
drink text = "x" * 1024
drink row = c.tuple([text])
drink values = [row] * 32
spillage { pour values } error { pour "caught" }
pour "later"
"""
    args = prepare(tmp_path, host, source, POLICY)
    launch(
        tmp_path,
        *args,
        "--max-steps",
        5000,
        "--max-stdout-bytes",
        24,
        code=1,
        output="",
        error=LIMIT_ERROR,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_deep_values_use_an_explicit_stack_and_share_nested_output(tmp_path, host):
    source = """glass nest() -> Any {
    pour "inner"
    drink mut tree: Any = 7
    times 1600 { tree = [tree] }
    return tree
}
pour nest()
"""
    args = prepare(tmp_path, host, source, POLICY)
    expected = "inner\n" + "[" * 1600 + "7" + "]" * 1600 + "\n"
    launch(tmp_path, *args, "--max-stdout-bytes", len(expected), output=expected)
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        len(expected) - 1,
        code=1,
        output="inner\n",
        error=LIMIT_ERROR,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_escaped_output_spans_quote_chunks_and_uses_utf8(tmp_path, host):
    source = r"""import "thirst::collections" as c
drink a = "'" + ("💧" * 540) + "\"\t\n"
drink b = ("x" * 512) + "'"
pour [a, b, c.encode_utf8(a), c.encode_utf8(b)]
"""
    a, b = "'" + "💧" * 540 + '"\t\n', "x" * 512 + "'"
    expected = repr([a, b, a.encode(), b.encode()]) + "\n"
    args = prepare(tmp_path, host, source, POLICY)
    size = len(expected.encode())
    launch(tmp_path, *args, "--max-stdout-bytes", size, output=expected)
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        size - 1,
        code=1,
        output="",
        error=LIMIT_ERROR,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_float_notation_spends_the_same_bytes_on_both_hosts(tmp_path, host):
    source = """pour [0, 1, -2, 1.5, 0.5, -0.0, true, false, none]
pour [0.000001, 0.0000001, 0.00001, 10000000000000000.0]
"""
    args = prepare(tmp_path, host, source, POLICY)
    first = "[0, 1, -2, 1.5, 0.5, -0.0, True, False, None]\n"
    expected = first + "[1e-06, 1e-07, 1e-05, 1e+16]\n"
    assert len(expected) == 75
    launch(tmp_path, *args, "--max-stdout-bytes", 75, output=expected)
    launch(
        tmp_path,
        *args,
        "--max-stdout-bytes",
        74,
        code=1,
        output=first,
        error=LIMIT_ERROR,
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_float_cutoffs_round_trip_and_preserve_integral_suffixes(tmp_path, host):
    source = """pour [0.0, -0.0001, 0.0001, 0.00009999999999999999, -0.000000012345]
pour 9999999999999998.0
pour -10000000000000000.0
pour 1234567890123456700000000.0
"""
    expected = (
        "[0.0, -0.0001, 0.0001, 9.999999999999999e-05, -1.2345e-08]\n"
        "9999999999999998.0\n-1e+16\n1.2345678901234568e+24\n"
    )
    args = prepare(tmp_path, host, source, POLICY)
    launch(tmp_path, *args, "--max-stdout-bytes", len(expected), output=expected)


def test_float_representation_includes_binary64_boundaries(tmp_path):
    values = [0.0, -0.0, math.ulp(0.0), sys.float_info.min, sys.float_info.max]
    for cutoff in (1e-4, 1e16):
        values.extend(
            (math.nextafter(cutoff, 0.0), cutoff, math.nextafter(cutoff, math.inf))
        )
    pairs = [[sign * v, repr(sign * v)] for v in values for sign in (1, -1)]
    run_node_probe(
        tmp_path,
        "const assert = require('node:assert/strict');\n"
        f"for (const [v, text] of {json.dumps(pairs, allow_nan=False)}) {{\n"
        "  assert.equal(__stdoutFloat(v), text);\n"
        "}\n"
        "assert.equal(__stdoutFloat(NaN), 'nan');\n"
        "assert.equal(__stdoutFloat(Infinity), 'inf');\n"
        "assert.equal(__stdoutFloat(-Infinity), '-inf');\n",
    )


def test_reference_builtin_print_accounts_for_spaces_and_lf(capsys):
    source = 'glass id(n: Int) -> Int { return n }\ndrink done = print(id, ["é"])\n'
    expected = "<callable> ['é']\n"
    size = len(expected.encode())
    for limit in (size, size - 1):
        with Interpreter(
            allow_ungoverned=True,
            execution_limits=ExecutionLimits(max_stdout_bytes=limit),
        ) as interpreter:
            if limit == size:
                interpreter.interpret(parse(source))
                assert capsys.readouterr().out == expected
            else:
                with pytest.raises(ExecutionStopped, match=LIMIT_ERROR):
                    interpreter.interpret(parse(source))
                assert capsys.readouterr().out == ""

"""Bounded whole-cluster slicing on both governed hosts."""

import io
import json
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang import grapheme_tools, js_grapheme, js_policy
from utf.thirsty_lang._grapheme_data import UNICODE_VERSION
from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.execution import (
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED
from utf.thirsty_lang.lexer import Lexer
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.text_tools import MAX_PARTS, MAX_TEXT_BYTES

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_js_source_modules import launch
from .test_portable_graphemes import IMPORT, WRITE
from .test_total_sequence_limit import run_sequences

HEADER = 'import "thirst::grapheme" as g\n'
DENY = "when true => DENY\n"


def test_large_input_without_split_limit_or_intermediate_result():
    cluster = "e" + "\u0301" * 70_000
    text = "X" * (MAX_PARTS + 1) + cluster
    assert grapheme_tools.slice_text(text, -1, len(text)) == cluster
    assert grapheme_tools.slice_text(text, -(10**200), 1) == "X"
    assert grapheme_tools.slice_text(text, 10**200, -1) == ""
    assert grapheme_tools.slice_text("", -1, 1) == ""
    for invalid in (None, False, 2.0, "1"):
        with pytest.raises(TypeError, match="Int"):
            grapheme_tools.slice_text("hi", invalid, 1)
        with pytest.raises(TypeError, match="Int"):
            grapheme_tools.slice_text("hi", 0, invalid)
    with pytest.raises(TypeError, match="String"):
        grapheme_tools.slice_text([], 0, 0)
    with pytest.raises(ValueError, match="invalid Unicode scalar"):
        grapheme_tools.slice_text("x\udfff", 0, 0)
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        grapheme_tools.slice_text("a" * (MAX_TEXT_BYTES + 1), 0, 1)


def test_slice_observes_cancellation_and_second_scan_limits():
    with closing(ExecutionDomain(ExecutionLimits(max_steps=3))) as domain:
        with pytest.raises(ExecutionStopped, match="cancelled"), domain.enter():
            assert domain.cancel()
            grapheme_tools.slice_text("x", 0, 1)
        with pytest.raises(ExecutionStopped, match="step limit"), domain.enter():
            grapheme_tools.slice_text("a" * 257, -1, 0)


def test_guide_and_typed_functions_under_authorized_import(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Unicode grapheme clusters\n")[
        1
    ]
    source = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    source += """drink number: Callable[String, Int] = grapheme.count
drink clusters: Callable[String, Reservoir[String]] = grapheme.split
glass prefix(text: String) -> String effects [] { return select(text, -10000000000000000000000, 1) }
pour middle
pour number(sample)
pour size(clusters(sample))
pour prefix(sample)
pour select(sample, -1, 10000000000000000000000)
"""
    compiled = compile_program(tmp_path, source, IMPORT + WRITE + DENY)
    run_both(tmp_path, *compiled, output="👩‍👩‍👧‍👦\n3\n3\ne\u0301\n🇺🇸\n")
    denied = compile_program(tmp_path, source, WRITE + DENY)
    run_both(tmp_path, *denied, code=2, output="", error="thirst::grapheme")


def test_both_hosts_exceed_split_capacity_and_stop_on_step_exhaustion(tmp_path):
    text = "A" * (MAX_PARTS + 1) + "🇯🇵"
    source = HEADER + f'pour g.slice("{text}", -1, {MAX_PARTS + 2})\n'
    run_sequences(tmp_path, source, 4, output="🇯🇵\n")
    program = compile_program(tmp_path, source)
    for host, entry in (("run", program[0]), ("run-js", program[1])):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            program[2],
            "--authority",
            "reader",
            "--max-steps",
            "300",
            code=1,
            output="",
            error="step limit exceeded",
        )


def test_empty_results_and_bad_dynamic_bounds_are_recoverable(tmp_path):
    source = HEADER + """drink bound: Any = true
spillage { g.slice("abc", bound, 2) } error { pour "invalid" }
pour size(g.slice("é", 1, 0))
pour size(g.slice("", -1, 20))
"""
    run_sequences(tmp_path, source, 0, output="invalid\n0\n0\n")


def test_checker_rejects_wrong_types_arity_and_contracts():
    program = HEADER + """drink text: Int = g.slice("e", 0, 1)
drink bad = g.slice(1, 0, 1)
drink start = g.slice("", true, 1)
drink end = g.slice("", 0, "1")
drink wrong = g.slice("abc", 0)
drink alias: Callable[String, Int, Int, Int] = g.slice
"""
    parser = Parser(Lexer(program).lex())
    ast = parser.parse()
    assert not parser.errors
    errors = Checker().check_all(ast)
    assert [item.code for item in errors] == ["E021"] * 4 + ["E030", "E021"]


def test_slice_protocol_is_private_exact_and_bounded():
    request = {
        "op": "grapheme-slice",
        "authority": "reader",
        "policy": IMPORT + DENY,
        "effects": [],
        "value": "X👩‍💻Y",
        "grapheme_version": UNICODE_VERSION,
        "start": 1,
        "stop": -1,
        "result_units": 5,
    }

    def exchange(envelope, private=True):
        output, error = io.BytesIO(), io.StringIO()
        status = js_policy._serve(
            io.BytesIO(json.dumps(envelope).encode()),
            output,
            error,
            private_json=private,
        )
        return status, output.getvalue()

    assert exchange(request) == (0, b"[1, 6]")
    assert exchange(request, False) == (1, b"")
    assert exchange({**request, "policy": DENY}) == (2, b"")
    assert exchange({**request, "grapheme_version": "0"}) == (1, b"")
    assert exchange({**request, "value": "\ud800"}) == (GUEST_OPERATION_FAILED, b"")
    for key in ("start", "stop", "result_units", "grapheme_version"):
        assert exchange({k: v for k, v in request.items() if k != key}) == (1, b"")
    for key in ("start", "stop"):
        for bad in (None, False, 1.5, "2", MAX_TEXT_BYTES + 1, -MAX_TEXT_BYTES - 1):
            assert exchange({**request, key: bad}) == (1, b"")
    assert exchange({**request, "extra": True}) == (1, b"")


def test_grapheme_invalid_input_precedes_work_on_both_hosts(tmp_path):
    with (
        closing(ExecutionDomain(ExecutionLimits(max_steps=1))) as domain,
        domain.enter(),
    ):
        for text, reason in (
            ("💧" * (MAX_TEXT_BYTES // 4 + 1), "byte limit"),
            (" " * 256 + "\ud800", "invalid Unicode scalar"),
        ):
            for fn, args in (
                (grapheme_tools.count, ()),
                (grapheme_tools.split, ()),
                (grapheme_tools.slice_text, (0, 0)),
                (grapheme_tools.slice_text, (-1, 0)),
            ):
                with pytest.raises(ValueError, match=reason):
                    fn(text, *args)
                assert domain.remaining_steps() == 1

    exact = "💧" * (MAX_TEXT_BYTES // 4)
    with (
        closing(ExecutionDomain(ExecutionLimits(max_steps=1024))) as domain,
        domain.enter(),
    ):
        assert grapheme_tools.slice_text(exact, 0, 1) == "💧"
        assert domain.remaining_steps() == 0

    run_node_probe(
        tmp_path,
        js_grapheme.RUNTIME + r"""
const assert = require('node:assert/strict');
const g = __stdlib.get('thirst::grapheme')();
__steps = __maxSteps - 1n;
__sequenceUnitsLeft = 0n;
for (const [text, reason] of [['💧'.repeat(262145), /byte limit/],
                              [' '.repeat(256) + '\ud800', /invalid Unicode scalar/]]) {
  for (const [name, ...args] of [['count'], ['split'], ['slice', 0n, 0n], ['slice', -1n, 0n]]) {
    assert.throws(() => g.get(name)(text, ...args),
                  err => !__isTerminal(err) && reason.test(err.message));
    assert.equal(__steps, __maxSteps - 1n);
    assert.equal(__sequenceUnitsLeft, 0n);
  }
}
__steps = __maxSteps - 1024n;
__graphemeInput("💧".repeat(262144));
assert.equal(__steps, __maxSteps);
""",
    )


def test_oversized_grapheme_slice_is_recoverable_in_guest(tmp_path):
    source = HEADER + """drink large = "💧" * 262145
spillage { g.slice(large, 0, 0) } error { pour "size" }
pour "done"
"""
    program = compile_program(tmp_path, source, IMPORT + WRITE + DENY)
    for host, entry in (("run", program[0]), ("run-js", program[1])):
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            program[2],
            "--authority",
            "reader",
            "--max-steps",
            "100",
            output="size\ndone\n",
        )


def test_node_rejects_invalid_scalar_offsets_before_spending(tmp_path):
    run_node_probe(
        tmp_path,
        js_grapheme.RUNTIME
        + "\nfunction decode(op, value) {\n"
        + js_grapheme.REPLY_TYPES
        + "}\n"
        + r"""
const assert = require('node:assert/strict');
const read = value => decode('grapheme-slice', value);
for (const offsets of [null, 'x', [], [1], [0, 1, 2], [false, 1], [0, 1.5],
                       [0, '1'], [-1, 2], [2, 1], [0, __textMaxBytes + 1]]) {
  assert.throws(() => read(offsets), /Invalid grapheme slice reply/);
}
assert.deepEqual(read([1, 2]), [1, 2]);
__sequenceUnitsLeft = 2n;
for (const offsets of [[0, 1], [1, 2], [0, 3]]) {
  assert.throws(() => __graphemeSlice('💧', offsets), __isTerminal);
}
assert.equal(__sequenceUnitsLeft, 2n);
assert.equal(__graphemeSlice('💧', [0, 2]), '💧');
assert.equal(__sequenceUnitsLeft, 0n);
""",
    )

"""Portable cumulative limits for Unicode transformations and private replies."""

import io
import json
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang import (
    casing_tools,
    grapheme_tools,
    js_casing,
    js_policy,
    text_tools,
)
from utf.thirsty_lang._casing_data import UNICODE_VERSION as CASING_VERSION
from utf.thirsty_lang._grapheme_data import UNICODE_VERSION as GRAPHEME_VERSION
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, SEQUENCE_STOP_STATUS

from .test_governed_js_host import run_node_probe
from .test_total_sequence_limit import run_sequences

IMPORTS = """import "thirst::text" as t
import "thirst::casing" as c
import "thirst::grapheme" as g
"""


@pytest.mark.parametrize(
    ("expression", "cost", "size"),
    [
        ('t.trim("  💧 ")', 2, 1),
        ('t.normalize("é", "NFD")', 2, 2),
        ('c.upper("ß", "und")', 2, 2),
        ('c.lower("İ", "und")', 2, 2),
        ('g.split("a\u0301💧")', 6, 2),
        ('g.slice("X👩‍💻e\u0301Y", 1, -1)', 7, 5),
    ],
)
def test_exact_and_one_short_are_terminal_on_both_hosts(
    tmp_path, expression, cost, size
):
    program = (
        IMPORTS + f"""spillage {{ pour size({expression}) }} error {{ pour "caught" }}
pour "continued"
"""
    )
    run_sequences(tmp_path, program, cost, output=f"{size}\ncontinued\n")
    run_sequences(tmp_path, program, cost - 1, stopped=True)


def test_guide_pipeline_shares_allowance_across_modules(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### Unicode result costs\n", 1)[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, program, 9, output="2\n")
    run_sequences(tmp_path, program, 8, stopped=True)


def test_zero_allows_empty_results_counts_and_ordinary_errors(tmp_path):
    program = IMPORTS + """spillage { t.normalize("x", "bad") } error { pour "form" }
spillage { c.upper("xx","bad") } error { pour "locale" }
pour g.count("a\u0301💧")
pour size(g.split(c.lower(t.normalize(t.trim("   ")), "tr")))
"""
    run_sequences(tmp_path, program, 0, output="form\nlocale\n2\n0\n")


@pytest.mark.parametrize(
    ("operation", "args", "expected", "units", "steps"),
    [
        (text_tools.trim, ("\u3000💧\u00a0",), "💧", 2, 1),
        (text_tools.trim, ("\ufeff\ufeff",), "\ufeff\ufeff", 2, 1),
        (text_tools.normalize, ("a" * 257,), "a" * 257, 257, 4),
        (text_tools.normalize, ("e\u0301",), "é", 1, 2),
        (text_tools.normalize, ("ﬃ", "NFKD"), "ffi", 3, 2),
        (text_tools.normalize, ("💧",), "💧", 2, 2),
        (casing_tools.lower, ("I\u0307", "tr"), "i", 1, 3),
        (casing_tools.upper, ("ß" * 129, "und"), "SS" * 129, 258, 3),
        (casing_tools.lower, ("💧", "und"), "💧", 2, 3),
        (grapheme_tools.split, ("a\u0301💧",), ["a\u0301", "💧"], 6, 1),
        (grapheme_tools.split, ("👩‍👩‍👧‍👦",), ["👩‍👩‍👧‍👦"], 12, 1),
        (grapheme_tools.count, ("e\u0301" * 129,), 129, 0, 2),
        (grapheme_tools.slice_text, ("💧" * 257, 0, 1), "💧", 2, 2),
        (grapheme_tools.slice_text, ("💧" * 257, -2, -1), "💧", 2, 4),
        (grapheme_tools.slice_text, ("💧" * 257, 8, 3), "", 0, 2),
    ],
)
def test_exact_unit_and_step_costs(operation, args, expected, units, steps):
    limits = ExecutionLimits(max_steps=steps, max_total_sequence_units=units)
    with closing(ExecutionDomain(limits)) as domain:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            assert operation(*args) == expected
            assert domain.remaining_steps() == 0
            charge_sequence_result(1)
        with domain.enter():
            assert operation(*args) == expected


def test_invalid_inputs_and_individual_limit_precede_result_charge():
    with (
        closing(ExecutionDomain(ExecutionLimits(max_total_sequence_units=0))) as domain,
        domain.enter(),
    ):
        with pytest.raises(ValueError, match="part limit"):
            grapheme_tools.split("a" * (text_tools.MAX_PARTS + 1))
        with pytest.raises(ValueError, match="nonstarter"):
            text_tools.normalize("x" + "\u0301" * 31)
        with pytest.raises(ValueError, match="invalid Unicode scalar"):
            text_tools.trim("\ud800")
        with pytest.raises(ValueError, match="locale"):
            casing_tools.upper("x", "bad")
        assert grapheme_tools.count("a" * (text_tools.MAX_PARTS + 1)) == 65_537
        assert text_tools.trim("\u00a0") == ""


def exchange(op, value, units, *, policy="when true => ALLOW", **options):
    envelope = dict(
        op=op,
        value=value,
        authority="reader",
        policy=policy,
        result_units=units,
        **options,
    )
    reply, errors = io.BytesIO(), io.StringIO()
    status = js_policy._serve(
        io.BytesIO(json.dumps(envelope).encode()), reply, errors, private_json=True
    )
    return status, reply.getvalue(), errors.getvalue()


@pytest.mark.parametrize(
    ("op", "value", "options", "cost", "expected"),
    [
        ("normalize-text", "e\u0301", {"form": "NFC"}, 1, "é"),
        (
            "casing-lower",
            "İ",
            {"locale": "und", "casing_version": CASING_VERSION},
            2,
            "i\u0307",
        ),
        (
            "casing-upper",
            "ß",
            {"locale": "und", "casing_version": CASING_VERSION},
            2,
            "SS",
        ),
        ("grapheme-split", "💧", {"grapheme_version": GRAPHEME_VERSION}, 3, ["💧"]),
        (
            "grapheme-slice",
            "💧a\u0301Z",
            {"grapheme_version": GRAPHEME_VERSION, "start": 1, "stop": -1},
            2,
            [2, 4],
        ),
    ],
)
def test_private_limit_prevents_reply_and_preserves_admission(
    op, value, options, cost, expected
):
    status, output, error = exchange(op, value, cost - 1, **options)
    assert (status, output) == (SEQUENCE_STOP_STATUS, b"")
    assert TOTAL_SEQUENCE_LIMIT_ERROR in error
    status, output, error = exchange(op, value, cost, **options)
    assert (status, json.loads(output), error) == (0, expected, "")
    status, output, error = exchange(
        op, value, 0, policy="when true => DENY", **options
    )
    assert (status, output) == (2, b"")
    assert "import" in error and TOTAL_SEQUENCE_LIMIT_ERROR not in error


@pytest.mark.parametrize("invalid", [-1, True, 0.5, "1", None, 1_114_113])
def test_private_limit_requires_a_bounded_nonnegative_integer(invalid):
    status, output, error = exchange("normalize-text", "a", invalid, form="NFC")
    assert (status, output) == (1, b"")
    assert error == "Invalid governed Node broker setup\n"


def test_count_cannot_receive_a_result_limit_and_bad_text_stays_recoverable():
    status, output, error = exchange(
        "grapheme-count", "x", 1, grapheme_version=GRAPHEME_VERSION
    )
    assert (status, output) == (1, b"")
    assert error == "Invalid governed Node broker setup\n"
    status, output, error = exchange("normalize-text", "x", 0, form="wrong")
    assert (status, output) == (GUEST_OPERATION_FAILED, b"")
    assert "normalization form" in error


def test_node_large_limits_are_clamped_without_loss(tmp_path):
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const ceiling = BigInt(__textMaxBytes + __textMaxParts);
for (const left of [0n, 1n, ceiling - 1n, ceiling, ceiling + 1n, (1n << 63n) - 1n]) {
  __sequenceUnitsLeft = left;
  assert.equal(__unicodeResultLimit(), Number(left > ceiling ? ceiling : left));
  assert.equal(__sequenceUnitsLeft, left);
}
""",
    )


def test_invalid_profiles_are_recoverable_before_scanning_even_with_one_step(tmp_path):
    limits = ExecutionLimits(max_steps=1, max_total_sequence_units=0)
    with closing(ExecutionDomain(limits)) as domain, domain.enter():
        for operation in (casing_tools.lower, casing_tools.upper):
            for locale in ("bad", "trX", "İ", "EN", "", "tr\\n", "undd"):
                with pytest.raises(ValueError, match="locale profile"):
                    operation("x" * 257, locale)
        assert domain.remaining_steps() == 1
    run_node_probe(
        tmp_path,
        js_casing.RUNTIME + r"""
const assert = require('node:assert/strict');
__steps = __maxSteps - 1n;
__sequenceUnitsLeft = 0n;
for (const op of ['casing-lower', 'casing-upper']) {
  for (const profile of ['bad', 'trX', 'İ', 'EN', '', 'tr\n', 'undd']) {
    assert.throws(() => __unicodeCase('x'.repeat(257), profile, op),
      err => !__isTerminal(err) && /locale profile/.test(err.message));
  }
}
assert.equal(__steps, __maxSteps - 1n);
assert.equal(__sequenceUnitsLeft, 0n);
""",
    )


@pytest.mark.parametrize(
    ("operation", "args", "input_steps"),
    [
        (text_tools.normalize, ("x",), 1),
        (text_tools.normalize, ("é", "NFD"), 1),
        (casing_tools.upper, ("ß", "und"), 1),
        (casing_tools.lower, ("İ", "und"), 2),
    ],
)
def test_result_limit_precedes_output_scan_when_both_are_exhausted(
    operation, args, input_steps
):
    for limit, reason in [(0, TOTAL_SEQUENCE_LIMIT_ERROR), (2, "step limit exceeded")]:
        limits = ExecutionLimits(max_steps=input_steps, max_total_sequence_units=limit)
        with (
            closing(ExecutionDomain(limits)) as domain,
            pytest.raises(ExecutionStopped, match=reason),
            domain.enter(),
        ):
            operation(*args)

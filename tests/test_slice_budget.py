"""Reserve slices against the same run allowance as native +, ^ and *."""

from itertools import product

import pytest

from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
)
from utf.thirsty_lang.sequences import (
    MAX_SEQUENCE_RESULT_UNITS,
    get_slice,
    repeat_sequence,
)

from .test_governed_js_host import run_node_probe
from .test_total_sequence_limit import run_sequences


def test_slices_share_the_run_allowance_with_other_operators(tmp_path):
    program = """import "thirst::collections" as c
drink head = [1, 2, 3, 4][::-2]
drink t = c.tuple([1, 2, 3])[:2]
drink data = c.bytes([0, 1, 2])[1:]
drink text = "a\U0001f4a7b"[::-1]
drink doubled = "a" * 2
drink both = [1] + [2]
pour head
pour text
spillage { drink over = both[:]; pour length(over) }
error { pour "recovered" }
"""
    # Slices and operators cost 16. Constructing the tuple and bytes adds 3 each.
    prefix = "[4, 2]\nb\U0001f4a7a\n"
    run_sequences(tmp_path, program, 22, output=prefix + "2\n")
    run_sequences(tmp_path, program, 21, stopped=True, output=prefix)


def test_only_selected_code_points_spend_units_and_bounds_clip(tmp_path):
    huge = 10**80
    program = f"""drink s = "a\U0001f4a7b\U00010437c"
pour s[-{huge}:{huge}:2]
pour s[{huge}:-{huge}:-2]
pour s[1::{huge}]
pour s[3::-{huge}]
pour s[2:4:-1]
"""
    run_sequences(tmp_path, program, 10, output="abc\ncba\n\U0001f4a7\n\U00010437\n\n")
    run_sequences(tmp_path, program, 9, output="abc\ncba\n\U0001f4a7\n", stopped=True)


def test_empty_results_and_invalid_stride_do_not_spend_units(tmp_path):
    program = """drink values = [1, 2, 3]
drink zero = 0
spillage { drink invalid = values[::zero] } error { pour "caught" }
pour values[3:1]
pour "abc"[1:1]
pour values[0:1]
"""
    run_sequences(tmp_path, program, 0, stopped=True, output="caught\n[]\n\n")


def test_imported_slice_cannot_spend_the_same_allowance_twice(tmp_path):
    (tmp_path / "clip.thirsty").write_text(
        "glass initial(s: String) -> String { return s[:1] }\n", encoding="utf-8"
    )
    program = """import "clip.thirsty" as clip
pour clip.initial("\U0001f4a7b")
pour clip.initial("ab")
"""
    run_sequences(tmp_path, program, 2, stopped=True, output="\U0001f4a7\n")


@pytest.mark.parametrize("sequence", [[1, 2, 3], (1, 2, 3), b"123", "a\U0001f4a7b"])
def test_clipped_slice_cost_matches_the_selected_result(sequence):
    endpoints = [None, -(10**50), -2, 0, 1, 3, 10**50]
    for start, stop, step in product(endpoints, endpoints, [None, -2, -1, 2, 10**50]):
        wanted = sequence[slice(start, stop, step)]
        units = (
            len(wanted.encode("utf-16-le")) // 2
            if isinstance(wanted, str)
            else len(wanted)
        )
        domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=units))
        try:
            with pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR):
                with domain.enter():
                    assert get_slice(sequence, start, stop, step) == wanted
                    repeat_sequence("x", 1)
        finally:
            domain.close()


def test_reference_overlarge_results_are_recoverable_and_unspent():
    limit = MAX_SEQUENCE_RESULT_UNITS
    domain = ExecutionDomain(ExecutionLimits(max_total_sequence_units=limit))
    text = "\U0001f4a7" * (limit // 2) + "x"
    try:
        with domain.enter():
            for source in (text, b"x" * (limit + 1)):
                with pytest.raises(ValueError, match="Sequence slice resource limit"):
                    get_slice(source, step=-1)
            assert len(get_slice(text, stop=-1)) == limit // 2
    finally:
        domain.close()


def test_node_overlarge_results_are_recoverable_and_unspent(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS", str(MAX_SEQUENCE_RESULT_UNITS)
    )
    monkeypatch.setenv("THIRSTY_JS_MAX_STEPS", "3000000")
    run_node_probe(
        tmp_path,
        r"""
const assert = require('node:assert/strict');
const limit = __sequenceLimit;
const text = '\u{1f4a7}'.repeat(limit / 2) + 'x';
for (const value of [text, new Array(limit + 1)]) {
  assert.throws(() => __slice(value, null, null, -1n, '1:1'), /Sequence slice resource limit/);
}
assert.equal(__slice(text, null, -1n, null, '2:1'), text.slice(0, -1));
assert.throws(() => __slice('x', null, null, null, '3:1'), /total sequence result limit/);
""",
    )

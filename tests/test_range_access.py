"""Checked, replayable range views and scalar access on both governed hosts."""

import json
from itertools import product
from pathlib import Path

import pytest

from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.expression_instructions import (
    IndexInstruction,
    MemberInstruction,
    SliceInstruction,
)
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.js_stdlib import RANGE_RUNTIME
from utf.thirsty_lang.range_value import RANGE_INTEGER_BITS, RangeValue
from utf.thirsty_lang.sequences import get_index, get_slice, set_index
from utf.thirsty_lang.typesys import IntType, RangeType

from .test_branch_narrowing import check
from .test_compiler_semantics import parse
from .test_function_effect_bounds import compile_program, run_both
from .test_governed_js_host import run_node_probe
from .test_integer_ranges import ALLOW, IMPORT
from .test_js_source_modules import launch, write
from .test_total_sequence_limit import run_sequences


def test_range_access_preserves_checked_instructions():
    module = check_module_ir(parse(IMPORT + """drink r: Range = ranges.between(4, 12, 3)
drink view = r[:: -1]
drink last = view[-1]
drink count = view.length
"""))
    for stmt, kind, result in zip(
        module.program.stmts[-3:],
        (SliceInstruction, IndexInstruction, MemberInstruction),
        (RangeType, IntType, IntType),
        strict=True,
    ):
        fact = module.expression_instruction(stmt.init_expr, kind)
        assert isinstance(fact.receiver_type, RangeType)
        assert isinstance(fact.result_type, result)


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("drink s: String = r[1]", "E021"),
        ("drink bad: Int = r[:]", "E021"),
        ("drink bad: Bool = r.length", "E021"),
        ("pour r[false]", "E901"),
        ("pour r[true:]", "E901"),
        ("pour r[::1.2]", "E901"),
        ("r[0] = 5", "E901"),
        ("r.length = 5", "E901"),
    ],
)
def test_static_range_diagnostics(statement, code):
    source = IMPORT + "drink mut r: Range = ranges.between(2, 9)\n" + statement
    assert any(error.code == code for error in check(source))


def test_documented_range_views_and_formatter(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Range indexing and lazy slices\n", 1
    )[1]
    example = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    formatted = format_program(parse(example))
    assert format_program(parse(formatted)) == formatted
    run_both(
        tmp_path,
        *compile_program(tmp_path, formatted, ALLOW),
        output="4\n12\n[12, 6]\n[12, 6]\nTrue\n",
    )


def test_large_positions_are_exact_and_cost_no_materialized_units(tmp_path):
    large = 10**100 + 7
    source = IMPORT + f"""glass tail(r: Range) -> Range effects [] {{
    return r[::-1][:3]
}}
drink r = ranges.between(0, {large})
drink view: Range = tail(r)
pour r.length
pour size(r)
pour length(r)
pour r[{large-2}]
pour r[-{large}]
pour r[1::3].length
pour r[::{large-1}][-1]
pour view.length
pour view[0]
pour view[-1]
pour view[::-1].step
"""
    run_sequences(
        tmp_path,
        source,
        0,
        output=f"{large}\n{large}\n{large}\n{large-2}\n0\n{(large+1)//3}\n{large-1}\n3\n{large-1}\n{large-3}\n1\n",
    )


def test_dynamic_invalid_access_is_recoverable_and_cannot_mutate(tmp_path):
    invalid = [
        "r[flag]",
        "r[5]",
        "r[-6]",
        "r[none]",
        "r[flag:]",
        "r[:flag]",
        "r[::0]",
        "r[::flag]",
        "r[0] = 99",
        "r.length = 0",
        "r[2:2][0]",
        "fake[::2]",
    ]
    source = IMPORT + """drink mut r: Any = ranges.between(10, 0, -2)
drink fake: Any = {"start": 10, "stop": 0, "step": -2}
drink flag: Any = true
"""
    for expr in invalid:
        source += (
            f'spillage {{ {expr}; pour "unexpected" }} error {{ pour "caught" }}\n'
        )
    source += """pour r[none:none:-2][1]
pour r.length
pour r[0]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="caught\n" * len(invalid) + "6\n5\n10\n",
    )


def test_range_operands_run_once_in_source_order(tmp_path):
    source = IMPORT + """glass interval() -> Range {
    pour "range"
    return ranges.between(0, 20, 2)
}
glass mark(i: Int) -> Int {
    pour i
    return i
}
pour interval()[mark(1):mark(8):mark(2)][mark(-1)]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="range\n1\n8\n2\n-1\n14\n",
    )


def test_range_slice_rejects_overflow_and_preserves_unaligned_stop(tmp_path):
    limit = (1 << RANGE_INTEGER_BITS) - 1
    source = IMPORT + f"""drink r = ranges.between({limit-5}, {limit}, 2)
pour r[:] == r
pour r[1:].stop == r.stop
pour r[1:].length
spillage {{ drink invalid = r[::{limit}] }} error {{ pour "stride" }}
drink low = ranges.between(-{limit}, 0)
spillage {{ drink invalid = low[::-1] }} error {{ pour "endpoint" }}
pour r.length
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW),
        output="True\nTrue\n2\nstride\nendpoint\n3\n",
    )


def test_imported_range_retains_permissions_and_iteration_budget(tmp_path):
    write(
        tmp_path / "counts.thirsty",
        IMPORT + """glass values() -> Range effects [] {
    return ranges.between(0, 10000000000)[::-2]
}
""",
    )
    source = 'import "counts.thirsty" as counts\ndrink values = counts.values()\n'
    source += "pour values[0]\nfor n in values {}\n"
    path, artifact, policy = compile_program(tmp_path, source)
    for command, entry in (("run", path), ("run-js", artifact)):
        launch(
            tmp_path,
            command,
            entry,
            "--policy",
            policy,
            "--authority",
            "test",
            "--max-steps",
            100,
            code=1,
            output="9999999999\n",
            error="step limit exceeded",
        )
    denied = 'when action == "import" and target == "thirst::range" => DENY\nwhen true => ALLOW\n'
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, denied),
        code=2,
        output="",
        error="governance denied",
    )


def test_host_index_protocol_is_never_invoked():
    class Foreign:
        def __index__(self):
            pytest.fail("foreign coercion ran")

    values = RangeValue(3, 20, 5)
    for obj in (False, Foreign()):
        with pytest.raises(TypeError):
            get_index(values, obj)
        with pytest.raises(TypeError):
            get_slice(values, None, None, obj)
    with pytest.raises(TypeError):
        set_index(values, 0, 9)
    with pytest.raises(IndexError):
        get_index(values, 10**5000)


def test_reference_and_node_against_native_range_slices(tmp_path):
    cases = []
    positions = [None, -(10**80), -4, -1, 0, 2, 5, 10**80]
    for bounds in [
        (0, 0, 1),
        (9, 3, 1),
        (1, 8, -2),
        (1, 2, 4),
        (-5, 14, 3),
        (8, -11, -4),
    ]:
        original = RangeValue(*bounds)
        for start, stop, stride in product(
            positions, positions, [None, -(10**30), -2, -1, 1, 3, 10**30]
        ):
            expected = list(range(*bounds)[slice(start, stop, stride)])
            view = get_slice(original, start, stop, stride)
            assert isinstance(view, RangeValue)
            assert view.length == len(expected)
            assert list(view) == expected
            for index, value in enumerate(expected):
                assert (
                    get_index(view, index)
                    == get_index(view, index - len(expected))
                    == value
                )
            args = [None if n is None else str(n) for n in (start, stop, stride)]
            result = [str(n) for n in (view.start, view.stop, view.step)]
            cases.append((bounds, args, result, expected))
    run_node_probe(
        tmp_path,
        RANGE_RUNTIME + "\nconst cases = " + json.dumps(cases) + ";\n" + r"""
const assert = require('node:assert/strict');
for (const [bounds, args, result, expected] of cases) {
  const input = __makeRange(...bounds.map(BigInt));
  const view = __slice(input, ...args.map(n => n === null ? null : BigInt(n)), '1:1');
  const record = __nominalValues.get(view);
  assert.deepEqual([...record.record.values()], result.map(BigInt));
  assert.equal(__member(view, 'length', '1:1'), BigInt(expected.length));
  expected.forEach((value, i) => {
    assert.equal(__get(view, BigInt(i), '1:1'), BigInt(value));
    assert.equal(__get(view, BigInt(i - expected.length), '1:1'), BigInt(value));
  });
  assert.throws(() => __get(view, BigInt(expected.length), '1:1'), /out of bounds/);
}
""",
    )

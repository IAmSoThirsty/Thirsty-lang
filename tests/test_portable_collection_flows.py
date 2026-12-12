"""Portable collection expressions use the same checked operations on both hosts."""

import pytest

from utf.thirsty_lang import cli
from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.expression_instructions import (
    DripInstruction,
    EvaporateInstruction,
    FloodInstruction,
)
from utf.thirsty_lang.typesys import IntType, ReservoirType, ValueChoiceType, VoidType

from .test_function_effect_bounds import compile_program, run_both


def test_flow_instructions_preserve_operands_and_inferred_types():
    program, errors, _ = cli._parse_source(
        "drink items = flood 9\ndrink item = drip items\ndrink cleared = evaporate items"
    )
    assert not errors
    module = check_module_ir(program)
    create, remove, clear = (statement.init_expr for statement in program.stmts)
    wrap = module.expression_instruction(create, FloodInstruction)
    assert wrap.target is create.target
    assert isinstance(wrap.target_type, IntType)
    assert isinstance(wrap.result_type, ReservoirType)
    assert isinstance(wrap.result_type.inner_type, IntType)
    pop = module.expression_instruction(remove, DripInstruction)
    assert pop.target is remove.target
    assert isinstance(pop.target_type, ReservoirType)
    assert isinstance(pop.result_type, ValueChoiceType)
    assert {type(item) for item in pop.result_type.alternatives} == {IntType, VoidType}
    empty = module.expression_instruction(clear, EvaporateInstruction)
    assert empty.target is clear.target
    assert isinstance(empty.target_type, ReservoirType)
    assert isinstance(empty.result_type, VoidType)
    with pytest.raises(ValueError, match="Missing checked DripInstruction"):
        module.expression_instruction(clear, DripInstruction)


def test_collection_flow_targets_evaluate_once_and_preserve_aliases(tmp_path):
    source = """drink values: Reservoir[Int] = [3, 5]
glass source() -> Reservoir[Int] {
    pour "visit"
    return values
}
drink same = flood source()
pour (drip source())
pour same
evaporate source()
pour values
pour (drip same)
pour (flood 12)
pour (drip 12)
pour (evaporate 12)
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="visit\nvisit\n5\n[3]\nvisit\n[]\nNone\n[12]\nNone\nNone\n",
    )


def test_evaporate_preserves_contracts_and_required_fields(tmp_path):
    source = """drink raw: Any = [7]
drink items: Reservoir[Int] = raw
drink table: Any = {"a": 3}
drink typed: Dict[String, Int] = table
drink wrapper: Any = quenched(5)
drink cell: Quenched[Int] = wrapper
evaporate raw
evaporate table
pour size(items)
pour size(typed)
spillage { push(raw, false); pour "wrong" } error { pour "list refused" }
spillage { table["a"] = false; pour "wrong" } error { pour "map refused" }
spillage { evaporate wrapper; pour "wrong" } error { pour "required fields" }
pour (condense cell)
push(raw, 9)
table["a"] = 4
pour (drip items)
pour typed["a"]
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="0\n0\nlist refused\nmap refused\nrequired fields\n5\n9\n4\n",
    )


def test_flows_inside_dependency_preserve_reference_and_wrap_scalars(tmp_path):
    (tmp_path / "flows.thirsty").write_text(
        """glass take(xs) { return drip xs }
glass wrap(x) { return flood x }
glass clear(xs) { evaporate xs }
""",
        encoding="utf-8",
    )
    source = """import "flows.thirsty" as ops
drink items = [7, 11]
drink other = ops.wrap(items)
pour ops.take(other)
pour items
ops.clear(items)
pour other
pour ops.wrap(42)
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="11\n[7]\n[]\n[42]\n")


@pytest.mark.parametrize(
    "mutation",
    [
        "drip data",
        "evaporate data",
        'evaporate data\n    data["b"] = 2\n    data["a"] = 1',
    ],
)
def test_collection_mutations_cannot_bypass_a_governed_checkpoint(tmp_path, mutation):
    argument = '{"a": 1, "b": 2}' if "\n" in mutation else "[1]"
    source = f"""glass change(data) -> Bool {{
    {mutation}
    return true
}}
glass use(data) requires change(data) {{
    pour "unexpected"
}}
use({argument})
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="",
        code=2,
        error="entry context changed",
    )


@pytest.mark.parametrize("operation", ["flood", "drip", "evaporate"])
def test_operand_effects_require_policy_approval(tmp_path, operation):
    source = (
        'glass source() -> Reservoir[Int] { pour "denied"; return [1] }\n'
        f"{operation} source()\n"
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, "when true => DENY\n"),
        output="",
        code=2,
        error="governance denied",
    )


def test_non_flow_artifacts_do_not_embed_the_collection_helpers(tmp_path):
    _, artifact, _ = compile_program(tmp_path, 'pour "plain"\n')
    built = artifact.read_text(encoding="utf-8")
    for helper in ("__flood(", "__drip(", "__evaporate("):
        assert helper not in built

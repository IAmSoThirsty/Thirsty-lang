"""The governed Node backend consumes checked types and effect bounds."""

from dataclasses import replace
from types import MappingProxyType

import pytest

from utf.thirsty_lang import checked_ir, cli, js_host
from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.effect_instructions import ImportModule, ReadStdin, WriteStdout
from utf.thirsty_lang.invocation_instructions import (
    CallInstruction,
    PipelineInstruction,
)
from utf.thirsty_lang.js_modules import check_source_types, compile_source_closure
from utf.thirsty_lang.typesys import (
    AnyType,
    FunctionType,
    IntType,
    ModuleType,
    ReservoirType,
    StringType,
    StructType,
)

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import write


def test_checked_ir_preserves_resolved_annotations_and_declared_effects():
    program, errors, _ = cli._parse_source(
        "type Items = Reservoir[Int]\n"
        'glass publish(items: Items) -> Items effects [write "stdout"] { '
        "pour items; return items }\n"
        "glass quiet() -> Int effects [] { return 1 }\n"
        "glass ordinary() -> Int { return 2 }\n"
    )
    assert not errors
    checked = check_module_ir(program)
    _, publish, quiet, ordinary = program.stmts
    descriptor = checked.resolve_annotation(publish, "Items")
    assert isinstance(descriptor, ReservoirType)
    assert isinstance(descriptor.inner_type, IntType)
    assert isinstance(checked.annotations, MappingProxyType)
    assert checked.declared_effects(publish) == frozenset({("write", "stdout")})
    assert checked.declared_effects(quiet) == frozenset()
    assert checked.declared_effects(ordinary) is None


def test_governed_emission_does_not_reparse_checked_annotations(monkeypatch):
    program, errors, source = cli._parse_source(
        "type Items = Reservoir[Int]\n"
        'glass publish(items: Items) -> Items effects [write "stdout"] { '
        "pour items; return items }\n"
        "publish([1])\n"
    )
    assert not errors

    def reject_reparse(*args, **kwargs):
        raise AssertionError("Node emission reparsed an already checked annotation")

    monkeypatch.setattr(js_host, "type_from_name", reject_reparse)
    artifact = cli._compile_governed_js(program, source, "when true => ALLOW\n")
    assert '["Reservoir", "Int"]' in artifact
    assert '}, [["write", "stdout"]]);' in artifact


def test_repeated_imports_have_distinct_checked_nominal_identities(tmp_path):
    write(
        tmp_path / "records.thirsty",
        "struct Row { amount: Int }\n"
        "glass same(row: Row) -> Row effects [] { return row }\n",
    )
    source = 'import "records.thirsty" as left\nimport "records.thirsty" as right\n'
    entry = write(tmp_path / "main.thirsty", source)
    program, errors, _ = cli._parse_source(source)
    assert not errors
    _, modules = compile_source_closure(entry, program, cli._parse_source)
    check_source_types(modules)
    first, second = (item.checked_ir for item in modules[1:])
    assert first is not None and second is not None
    left_type = first.resolve_annotation(first.program.stmts[1], "Row")
    right_type = second.resolve_annotation(second.program.stmts[1], "Row")
    assert isinstance(left_type, StructType) and isinstance(right_type, StructType)
    assert left_type.declaration_id is not right_type.declaration_id
    artifact = cli._compile_governed_js(
        program, source, "when true => ALLOW\n", modules=modules
    )
    assert '"Row@1:1:1"' in artifact
    assert '"Row@2:1:1"' in artifact


@pytest.mark.parametrize(
    ("argument", "code", "output"), [("1", 0, "1\n"), ('"text"', 2, "")]
)
def test_type_tests_in_governed_predicates_work_on_both_hosts(
    tmp_path, argument, code, output
):
    source, artifact, policy = compile_program(
        tmp_path,
        f"""type Checked = Int
glass count(value: Any) -> Any effects []
    requires value is Checked ensures result is Checked {{ return value }}
pour count({argument})
""",
        "when true => ALLOW\n",
    )
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=code,
        output=output,
        error="Governance denied" if code else None,
    )


_EFFECT_PROGRAM = """import "thirst::grapheme" as grapheme
drink mut message: String = ""
sip message
pour message
"""


def test_checked_io_and_import_instructions_retain_types_and_targets():
    program, errors, _ = cli._parse_source(_EFFECT_PROGRAM)
    assert not errors
    module = check_module_ir(program)
    import_stmt, _, sip, pour = program.stmts
    load = module.effect_instruction(import_stmt, ImportModule)
    read = module.effect_instruction(sip, ReadStdin)
    write_instruction = module.effect_instruction(pour, WriteStdout)

    assert load.effect == ("import", "thirst::grapheme")
    assert load.binding == "grapheme"
    assert isinstance(load.result_type, ModuleType)
    assert read.effect == ("read", "stdin")
    assert read.target is sip.target
    assert isinstance(read.target_type, StringType)
    assert isinstance(read.result_type, StringType)
    assert write_instruction.effect == ("write", "stdout")
    assert write_instruction.value is pour.value
    assert isinstance(write_instruction.value_type, StringType)
    assert isinstance(module.effect_instructions, MappingProxyType)


@pytest.mark.parametrize(
    ("index", "kind"), [(0, ImportModule), (2, ReadStdin), (3, WriteStdout)]
)
def test_governed_emitter_requires_each_checked_effect_instruction(
    monkeypatch, index, kind
):
    program, errors, source = cli._parse_source(_EFFECT_PROGRAM)
    assert not errors
    module = check_module_ir(program)
    facts = dict(module.effect_instructions)
    del facts[id(program.stmts[index])]
    without_instruction = replace(module, effect_instructions=MappingProxyType(facts))
    monkeypatch.setattr(
        checked_ir, "check_module_ir", lambda _program: without_instruction
    )

    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(program, source, "when true => ALLOW" + chr(10))


_INVOCATIONS = """fountain Jar { drink count: Int = 0 }
glass add(value: Int, step: Int = 1) -> Int effects [] { return value + step }
drink named = add(step: 2, value: 3)
drink erased: Any = add
drink dynamic = erased(5)
drink made = new Jar()
drink lhs = 2 | "stage"
drink rhs = 2 -> "stage"
"""


def test_invocation_facts_preserve_argument_order_types_and_fallbacks():
    program, errors, _ = cli._parse_source(_INVOCATIONS)
    assert not errors
    checked = check_module_ir(program)
    named = checked.invocation_instruction(program.stmts[2].init_expr, CallInstruction)
    dynamic = checked.invocation_instruction(
        program.stmts[4].init_expr, CallInstruction
    )
    constructor = checked.invocation_instruction(
        program.stmts[5].init_expr, CallInstruction
    )
    pipe = checked.invocation_instruction(
        program.stmts[6].init_expr, PipelineInstruction
    )
    pipeline = checked.invocation_instruction(
        program.stmts[7].init_expr, PipelineInstruction
    )
    assert tuple(arg.value for arg in named.arguments) == (2, 3)
    assert named.argument_names == ("step", "value")
    assert all(isinstance(arg_type, IntType) for arg_type in named.argument_types)
    assert isinstance(named.callee_type, FunctionType)
    assert named.callee_type.effects == frozenset()
    assert isinstance(named.result_type, IntType)
    assert isinstance(dynamic.callee_type, AnyType)
    assert isinstance(dynamic.result_type, AnyType)
    assert constructor.callee == "Jar"
    assert constructor.arguments == ()
    assert pipe.return_input and isinstance(pipe.result_type, IntType)
    assert not pipeline.return_input and isinstance(pipeline.stage_type, StringType)
    assert isinstance(pipeline.result_type, StringType)
    assert isinstance(checked.invocation_instructions, MappingProxyType)


@pytest.mark.parametrize(
    ("statement", "kind"),
    [
        (2, CallInstruction),
        (5, CallInstruction),
        (6, PipelineInstruction),
        (7, PipelineInstruction),
    ],
)
def test_node_build_rejects_missing_checked_invocations(monkeypatch, statement, kind):
    program, errors, source = cli._parse_source(_INVOCATIONS)
    assert not errors
    module = check_module_ir(program)
    facts = dict(module.invocation_instructions)
    del facts[id(program.stmts[statement].init_expr)]
    without_instruction = replace(
        module, invocation_instructions=MappingProxyType(facts)
    )
    monkeypatch.setattr(
        checked_ir, "check_module_ir", lambda _program: without_instruction
    )

    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(program, source, "when true => ALLOW" + chr(10))


@pytest.mark.parametrize(
    ("flag", "code", "output"), [("true", 0, "1" + chr(10)), ("false", 2, "")]
)
def test_unknown_constructor_in_contract_preserves_runtime_short_circuit(
    tmp_path, flag, code, output
):
    text = (
        f"glass gate() requires {flag} or (new Missing()) {{ return 1 }}"
        + chr(10)
        + "pour gate()"
        + chr(10)
    )
    source, artifact, policy = compile_program(
        tmp_path, text, "when true => ALLOW" + chr(10)
    )
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        code=code,
        output=output,
        error="Governance denied" if code else None,
    )

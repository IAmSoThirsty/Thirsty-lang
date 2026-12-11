"""The governed Node backend consumes checked types and effect bounds."""

from dataclasses import replace
from types import MappingProxyType

import pytest

from utf.thirsty_lang import checked_ir, cli, js_host
from utf.thirsty_lang.ast import AssignStmt, Identifier
from utf.thirsty_lang.checked_ir import check_module_ir
from utf.thirsty_lang.control_flow_instructions import (
    BranchInstruction,
    CleanupInstruction,
    CStyleForInstruction,
    ForEachInstruction,
    LoopTransferInstruction,
    MatchInstruction,
    ReturnInstruction,
    SpillageInstruction,
    ThrowInstruction,
    TimesInstruction,
    WhileInstruction,
    YieldInstruction,
)
from utf.thirsty_lang.effect_instructions import ImportModule, ReadStdin, WriteStdout
from utf.thirsty_lang.expression_instructions import (
    BinaryInstruction,
    CombineInstruction,
    CondenseInstruction,
    DictComprehensionInstruction,
    DictLiteralInstruction,
    GuardExpressionInstruction,
    IndexInstruction,
    MemberInstruction,
    QuenchedLiteralInstruction,
    ReservoirComprehensionInstruction,
    ReservoirLiteralInstruction,
    ResultLiteralInstruction,
    SliceInstruction,
    TypeTestInstruction,
    UnaryInstruction,
)
from utf.thirsty_lang.invocation_instructions import (
    CallInstruction,
    PipelineInstruction,
)
from utf.thirsty_lang.js_modules import check_source_types, compile_source_closure
from utf.thirsty_lang.token import TokenType
from utf.thirsty_lang.typesys import (
    AnyType,
    BoolType,
    ConstructorType,
    DictType,
    EnumType,
    FountainType,
    FunctionType,
    IntType,
    ModuleType,
    QuenchedType,
    ReservoirType,
    ResultType,
    StringType,
    StructType,
    VoidType,
)
from utf.thirsty_lang.write_instructions import (
    AssignValue,
    DeclareVariable,
    IndexDestination,
    MemberDestination,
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
    assert module.write_instructions.keys() == {id(program.stmts[1])}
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


_CONTROL_FLOW = """enum Outcome { Empty, Ready(quantity: Int, label: String) }
drink mut counter = 0
thirsty (true) { pour "then" } hydrated { pour "else" }
refill (counter < 1) { counter = counter + 1; break }
refill (drink i = 0; i < 2; i = i + 1) {
    thirsty (i == 0) { continue }
    pour i
}
refill (item in [3, 4]) { pour item }
times 2 { pour counter }
match (Outcome.Ready(5, "ready")) as Outcome {
    case Empty { pour "empty" }
    case Ready(quantity, label) { pour label; pour quantity }
}
"""


def _make_control_flow_ir():
    program, errors, source = cli._parse_source(_CONTROL_FLOW)
    assert not errors
    return check_module_ir(program), source


def test_checked_control_flow_records_branch_types_and_bindings():
    module, _ = _make_control_flow_ir()
    _, _, branch, conditional, c_style, each, times, match = module.program.stmts
    facts = module.control_flow_instruction
    assert isinstance(module.control_flow_instructions, MappingProxyType)
    assert isinstance(facts(branch, BranchInstruction).condition_type, BoolType)
    assert facts(branch, BranchInstruction).else_body is branch.else_block
    assert isinstance(facts(conditional, WhileInstruction).condition_type, BoolType)
    assert (
        facts(conditional.body.statements[-1], LoopTransferInstruction).operation
        == "break"
    )
    assert facts(c_style, CStyleForInstruction).initializer is c_style.initializer
    assert facts(c_style, CStyleForInstruction).update is c_style.update
    c_style_branch = c_style.body.statements[0]
    assert (
        facts(
            c_style_branch.then_block.statements[0], LoopTransferInstruction
        ).operation
        == "continue"
    )
    iteration = facts(each, ForEachInstruction)
    assert iteration.binding == "item"
    assert isinstance(iteration.iterable_type, ReservoirType)
    assert isinstance(iteration.element_type, IntType)
    assert isinstance(facts(times, TimesInstruction).count_type, IntType)
    match_fact = facts(match, MatchInstruction)
    assert isinstance(match_fact.subject_type, EnumType)
    assert isinstance(match_fact.constructor_type, ConstructorType)
    empty, ready = match_fact.cases
    assert empty.bindings is None
    assert ready.bindings == (("quantity", IntType()), ("label", StringType()))


@pytest.mark.parametrize(
    ("statement", "kind"),
    [
        (2, BranchInstruction),
        (3, WhileInstruction),
        (4, CStyleForInstruction),
        (5, ForEachInstruction),
        (6, TimesInstruction),
        (7, MatchInstruction),
        (3, LoopTransferInstruction),
    ],
)
def test_node_build_rejects_missing_checked_control_flow(monkeypatch, statement, kind):
    module, source = _make_control_flow_ir()
    program = module.program
    node = program.stmts[statement]
    if kind is LoopTransferInstruction:
        node = node.body.statements[-1]
    facts = dict(module.control_flow_instructions)
    del facts[id(node)]
    missing = replace(module, control_flow_instructions=MappingProxyType(facts))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: missing)

    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(program, source, "when true => ALLOW\n")


def test_governed_control_flow_uses_checked_operands(monkeypatch):
    module, source = _make_control_flow_ir()
    program = module.program
    branch = program.stmts[2]
    facts = dict(module.control_flow_instructions)
    # Only the recorded condition changes; the parsed expression stays true.
    facts[id(branch)] = replace(
        module.control_flow_instruction(branch, BranchInstruction),
        condition=replace(branch.condition, value=False),
    )
    modified = replace(module, control_flow_instructions=MappingProxyType(facts))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: modified)

    generated = cli._compile_governed_js(program, source, "when true => ALLOW\n")
    assert "if (__truth((__step('3:10'), false))) {" in generated
    assert "if (__truth((__step('3:10'), true))) {" not in generated


def test_checked_control_flow_on_both_hosts(tmp_path):
    source, artifact, policy = compile_program(
        tmp_path,
        _CONTROL_FLOW,
        'when action == "write" and target == "stdout" => ALLOW\n',
    )
    run_both(
        tmp_path, source, artifact, policy, output="then\n1\n3\n4\n1\n1\nready\n5\n"
    )


_TRANSFERS = """glass result() -> Int {
    drink mut answer: Int
    spillage {
        cleanup { throw "ordinary failure" } finally { pour "inner cleanup" }
    } error (problem) {
        pour problem
        answer = 7
    } error {
        pour "unreachable handler"
    }
    cleanup { return answer } finally { pour "return cleanup" }
}
glass* values() -> Unfold[Int] {
    cleanup { yield result(); yield 8 } finally { pour "generator cleanup" }
}
glass done() -> Void { return; }
done()
refill (item in values()) { pour item }
"""


def _make_transfer_ir():
    program, errors, source = cli._parse_source(_TRANSFERS)
    assert not errors
    return check_module_ir(program), source


def test_checked_transfers_keep_types_and_the_effective_recovery_handler():
    module, _ = _make_transfer_ir()
    result, values, done, *_ = module.program.stmts
    _, spillage, exit_cleanup = result.body.statements
    facts = module.control_flow_instruction
    recovery = facts(spillage, SpillageInstruction).handler
    assert recovery is not None
    assert recovery.binding == "problem"
    assert isinstance(recovery.binding_type, AnyType)
    assert recovery.body is spillage.handlers[0][1]
    inner_cleanup = spillage.body.statements[0]
    raised = facts(inner_cleanup.body.statements[0], ThrowInstruction)
    assert isinstance(raised.value_type, StringType)
    finalizer = facts(exit_cleanup, CleanupInstruction)
    assert finalizer.finalizer is exit_cleanup.finalizer
    returned = facts(finalizer.body.statements[0], ReturnInstruction)
    assert isinstance(returned.value_type, IntType)
    assert isinstance(returned.return_type, IntType)
    yielded = facts(values.body.statements[0].body.statements[0], YieldInstruction)
    assert isinstance(yielded.value_type, IntType)
    assert isinstance(yielded.item_type, IntType)
    bare = facts(done.body.statements[0], ReturnInstruction)
    assert bare.value is None
    assert isinstance(bare.value_type, VoidType)


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ((0, "body", 1), SpillageInstruction),
        ((0, "body", 2), CleanupInstruction),
        ((0, "body", 1, "body", 0, "body", 0), ThrowInstruction),
        ((0, "body", 2, "body", 0), ReturnInstruction),
        ((1, "body", 0, "body", 0), YieldInstruction),
        ((2, "body", 0), ReturnInstruction),
    ],
)
def test_node_build_rejects_missing_checked_transfers(monkeypatch, path, kind):
    module, source = _make_transfer_ir()
    node = module.program.stmts
    for part in path:
        node = getattr(node, part).statements if isinstance(part, str) else node[part]
    facts = dict(module.control_flow_instructions)
    del facts[id(node)]
    missing = replace(module, control_flow_instructions=MappingProxyType(facts))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: missing)

    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(module.program, source, "when true => ALLOW\n")


def test_checked_transfers_and_effective_handler_on_both_hosts(tmp_path):
    source, artifact, policy = compile_program(tmp_path, _TRANSFERS)
    run_both(
        tmp_path,
        source,
        artifact,
        policy,
        output="inner cleanup\nordinary failure\nreturn cleanup\n7\n8\ngenerator cleanup\n",
    )


def test_unreachable_later_handler_still_receives_local_diagnostics():
    program, errors, _ = cli._parse_source(
        _TRANSFERS.replace('pour "unreachable handler"', "pour missing_handler_name")
    )
    assert not errors
    with pytest.raises(ValueError, match="Unknown identifier: 'missing_handler_name'"):
        check_module_ir(program)


_WRITES = """type Total = Int
struct Cell { value: Int }
drink mut total: Total
drink items: Reservoir[Int] = [0, 0]
drink cell = Cell(0)
drink mut trace: String = ""
glass value() -> Int { trace = trace + "V"; return 4 }
glass receiver() -> Reservoir[Int] { trace = trace + "R"; return items }
glass position() -> Int { trace = trace + "K"; return 1 }
glass member_receiver() -> Cell { trace = trace + "M"; return cell }
glass local(n: Int) -> Int {
    drink mut local_total: Total = n
    local_total = 7
    return local_total
}
total = 2
receiver()[position()] = value()
member_receiver().value = value()
drink alias: Any = items
spillage { alias[1] = "wrong" } error { trace = trace + "X" }
pour trace
pour [total, items[1], cell.value, local(5)]
"""


def _make_write_ir():
    program, errors, source = cli._parse_source(_WRITES)
    assert not errors
    return check_module_ir(program), source


def test_checked_writes_keep_binding_types_and_mutation_operands():
    module, _ = _make_write_ir()
    declarations = {
        fact.name: fact
        for fact in module.write_instructions.values()
        if isinstance(fact, DeclareVariable)
    }
    assert isinstance(module.write_instructions, MappingProxyType)
    assert declarations["total"].mutable and declarations["total"].initializer is None
    assert declarations["total"].annotation == "Total"
    assert isinstance(declarations["total"].binding_type, IntType)
    assert declarations["total"].initializer_type is None
    assert isinstance(declarations["local_total"].initializer_type, IntType)
    assert isinstance(declarations["items"].binding_type, ReservoirType)
    assert declarations["cell"].annotation is None

    named, index, member = [
        module.write_instruction(stmt, AssignValue)
        for stmt in module.program.stmts
        if isinstance(stmt, AssignStmt)
    ]
    assert isinstance(named.destination, Identifier)
    assert named.destination.name == "total"
    assert isinstance(named.value_type, IntType)
    assert isinstance(index.destination, IndexDestination)
    assert isinstance(index.destination.receiver_type, ReservoirType)
    assert isinstance(index.destination.key_type, IntType)
    assert index.target_types == (IntType(),)
    assert isinstance(member.destination, MemberDestination)
    assert member.destination.name == "value"
    assert member.target_types == (IntType(),)


@pytest.mark.parametrize(
    ("kind", "selector"),
    [
        (DeclareVariable, "total"),
        (DeclareVariable, "local_total"),
        (AssignValue, Identifier),
        (AssignValue, MemberDestination),
        (AssignValue, IndexDestination),
    ],
)
def test_node_rejects_missing_checked_writes(monkeypatch, kind, selector):
    module, source = _make_write_ir()
    records = dict(module.write_instructions)
    if kind is DeclareVariable:
        missing = next(
            key
            for key, fact in records.items()
            if isinstance(fact, DeclareVariable) and fact.name == selector
        )
    else:
        missing = next(
            key
            for key, fact in records.items()
            if isinstance(fact, AssignValue) and isinstance(fact.destination, selector)
        )
    del records[missing]
    changed = replace(module, write_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)

    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(module.program, source, "when true => ALLOW\n")


def test_governed_write_uses_recorded_value(monkeypatch):
    module, source = _make_write_ir()
    stmt = next(stmt for stmt in module.program.stmts if isinstance(stmt, AssignStmt))
    instruction = module.write_instruction(stmt, AssignValue)
    value = instruction.value
    assert value.value == 2
    records = dict(module.write_instructions)
    records[id(stmt)] = replace(instruction, value=replace(value, value=9))
    changed = replace(module, write_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)

    generated = cli._compile_governed_js(module.program, source, "when true => ALLOW\n")
    line, column = value.span[:2]
    assert f"(__step('{line}:{column}'), 9n)" in generated
    assert f"(__step('{line}:{column}'), 2n)" not in generated


_EXPRESSIONS = """fountain Cell {}
drink sample = new Cell()
drink number = -4 + 2
drink parts = [1] ^ [2]
drink gated = thirst (sample is Cell) quench true
drink condition = true and (not false)
"""


def _make_expression_ir():
    program, errors, source = cli._parse_source(_EXPRESSIONS)
    assert not errors, errors
    return check_module_ir(program), source


def test_checked_expression_facts_retain_operators_and_resolved_types():
    module, _ = _make_expression_ir()
    fountain, _, number, parts, gated, condition = module.program.stmts
    assert isinstance(module.expression_instructions, MappingProxyType)
    binary = module.expression_instruction(number.init_expr, BinaryInstruction)
    assert binary.operator is TokenType.PLUS
    assert binary.left is number.init_expr.left
    assert binary.right is number.init_expr.right
    assert isinstance(binary.left_type, IntType)
    assert isinstance(binary.right_type, IntType)
    assert isinstance(binary.result_type, IntType)
    unary = module.expression_instruction(binary.left, UnaryInstruction)
    assert unary.operator is TokenType.MINUS
    assert unary.operand.value == 4
    assert isinstance(unary.operand_type, IntType)
    assert isinstance(unary.result_type, IntType)
    combine = module.expression_instruction(parts.init_expr, CombineInstruction)
    assert combine.operator == "^"
    for descriptor in (combine.left_type, combine.right_type, combine.result_type):
        assert isinstance(descriptor, ReservoirType)
        assert isinstance(descriptor.inner_type, IntType)
    guard = module.expression_instruction(gated.init_expr, GuardExpressionInstruction)
    assert guard.condition is gated.init_expr.condition
    assert guard.value is gated.init_expr.expr
    assert isinstance(guard.condition_type, BoolType)
    assert isinstance(guard.value_type, BoolType)
    assert isinstance(guard.result_type, BoolType)
    test = module.expression_instruction(guard.value, TypeTestInstruction)
    assert test.annotation == "Cell"
    assert isinstance(test.value_type, FountainType)
    assert isinstance(test.target_type, FountainType)
    assert test.value_type.declaration_id is test.target_type.declaration_id is fountain
    lazy = module.expression_instruction(condition.init_expr, BinaryInstruction)
    assert lazy.operator is TokenType.AND
    assert isinstance(lazy.result_type, BoolType)


@pytest.mark.parametrize(
    "kind",
    [
        BinaryInstruction,
        UnaryInstruction,
        CombineInstruction,
        GuardExpressionInstruction,
        TypeTestInstruction,
    ],
)
def test_governed_node_rejects_missing_checked_expression(monkeypatch, kind):
    module, source = _make_expression_ir()
    records = dict(module.expression_instructions)
    key = next(key for key, fact in records.items() if isinstance(fact, kind))
    del records[key]
    changed = replace(module, expression_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)
    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(module.program, source, "when true => ALLOW\n")


def test_governed_expression_uses_checked_operator_operands_and_target(monkeypatch):
    module, source = _make_expression_ir()
    _, _, number, parts, gated, _ = module.program.stmts
    records = dict(module.expression_instructions)
    binary = module.expression_instruction(number.init_expr, BinaryInstruction)
    unary = module.expression_instruction(binary.left, UnaryInstruction)
    combine = module.expression_instruction(parts.init_expr, CombineInstruction)
    guard = module.expression_instruction(gated.init_expr, GuardExpressionInstruction)
    test = module.expression_instruction(guard.value, TypeTestInstruction)
    records[id(number.init_expr)] = replace(
        binary, operator=TokenType.STAR, right=replace(binary.right, value=23)
    )
    records[id(binary.left)] = replace(unary, operand=replace(unary.operand, value=8))
    records[id(parts.init_expr)] = replace(combine, operator="||")
    records[id(gated.init_expr)] = replace(
        guard, condition=replace(guard.condition, value=False)
    )
    records[id(guard.value)] = replace(test, target_type=IntType())
    changed = replace(module, expression_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)

    generated = cli._compile_governed_js(module.program, source, "when true => ALLOW\n")
    assert '__binary("*",' in generated and '__binary("+",' not in generated
    assert ", 23n)" in generated and ", 2n)" in generated  # The reservoir still uses 2.
    assert ", 8n)" in generated and ", 4n)" not in generated
    assert '__combine("||",' in generated and '__combine("^",' not in generated
    line, column = guard.condition.span[:2]
    assert f"__truth((__step('{line}:{column}'), false)) ?" in generated
    assert '), "Int",' in generated
    assert "__fountainReady_" not in generated


def test_checked_expressions_keep_lazy_and_eager_evaluation_on_both_hosts(tmp_path):
    source = """drink mut trace: String = ""
glass mark(label: String, outcome: Bool) -> Bool {
    trace = trace + label
    return outcome
}
fountain Cell {}
pour (mark("A", false) and mark("skipped", true))
pour (mark("B", true) or mark("skipped", false))
pour (mark("C", false) || mark("D", true))
pour (thirst mark("skipped", true) quench mark("E", false))
pour (thirst (not mark("G", false)) quench mark("F", true))
pour new Cell() is Cell
pour -3 + 2
pour trace
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="False\nTrue\nTrue\nNone\nTrue\nTrue\n-1\nABCDEFG\n",
    )


def test_runtime_only_type_test_keeps_the_resolved_type_of_an_erasing_alias(tmp_path):
    source = """type Ignore[T] = Int
glass gate() requires true or (glass() {
    return 1 is Ignore[Later]
})() { return 1 }
pour gate()
drink Later = 0
"""
    program, errors, _ = cli._parse_source(source)
    assert not errors
    checked = check_module_ir(program)
    test = next(
        fact
        for fact in checked.expression_instructions.values()
        if isinstance(fact, TypeTestInstruction)
    )
    assert test.annotation == "Ignore[Later]"
    assert isinstance(test.target_type, IntType)
    run_both(tmp_path, *compile_program(tmp_path, source), output="1\n")


def test_checked_writes_preserve_order_and_alias_guards_on_both_hosts(tmp_path):
    source, artifact, policy = compile_program(tmp_path, _WRITES)
    run_both(tmp_path, source, artifact, policy, output="VRKVMX\n[2, 4, 4, 7]\n")


_PREDICATE_WRITE_CASES = [
    pytest.param("missing = 1; return false", "", id="unknown-assignment"),
    pytest.param(
        "later = 1; return false", "drink mut later = 0\n", id="pending-assignment"
    ),
    pytest.param(
        "drink repeated = 1; drink repeated: Int = abs(2); return false",
        "",
        id="duplicate-initializer",
    ),
]


def _predicate_write_program(body, suffix, flag="true"):
    return (
        f"glass gate() requires {flag} or (glass() {{ {body} }})() {{ return 1 }}\n"
        + suffix
        + "pour gate()\n"
    )


@pytest.mark.parametrize(("body", "suffix"), _PREDICATE_WRITE_CASES)
def test_checked_predicate_writes_compile_past_unreached_diagnostics(body, suffix):
    program, issues, source = cli._parse_source(_predicate_write_program(body, suffix))
    assert not issues
    assert cli._compile_governed_js(program, source, "when true => ALLOW\n")


@pytest.mark.parametrize(
    ("flag", "code", "output"), [("true", 0, "1\n"), ("false", 2, "")]
)
def test_checked_predicate_writes_keep_runtime_short_circuit(
    tmp_path, flag, code, output
):
    text = _predicate_write_program("missing = 1; return false", "", flag)
    source, artifact, policy = compile_program(tmp_path, text)
    run_both(tmp_path, source, artifact, policy, code=code, output=output)


@pytest.mark.parametrize(
    ("text", "diagnostic"),
    [("missing = 1", "E011"), ("drink a = 1\ndrink a = 2", "E010")],
)
def test_checked_writes_preserve_ordinary_source_diagnostics(text, diagnostic):
    program, issues, _ = cli._parse_source(text)
    assert not issues
    with pytest.raises(ValueError, match=diagnostic):
        check_module_ir(program)


_COLLECTION_EXPRESSIONS = """struct Cell { value: Int }
drink cell = Cell(7)
drink items = [2, 3, 4]
drink member = cell.value
drink indexed = items[1]
drink sliced = items[1::none]
drink selected = [column for row in items thirsty row > 2 for column in [row]]
drink mapping = {name: 17 for name in ["ok"]}
"""


def _make_collection_ir():
    program, errors, source = cli._parse_source(_COLLECTION_EXPRESSIONS)
    assert not errors, errors
    return check_module_ir(program), source


def test_collection_expression_facts_retain_types_and_scopes():
    module, _ = _make_collection_ir()
    struct, _, _, member, index, sliced, selected, mapping = module.program.stmts
    field = module.expression_instruction(member.init_expr, MemberInstruction)
    assert field.receiver is member.init_expr.obj
    assert field.member == "value"
    assert isinstance(field.receiver_type, StructType)
    assert field.receiver_type.declaration_id is struct
    assert isinstance(field.result_type, IntType)
    subscript = module.expression_instruction(index.init_expr, IndexInstruction)
    assert subscript.receiver is index.init_expr.obj
    assert subscript.index is index.init_expr.index
    assert isinstance(subscript.receiver_type, ReservoirType)
    assert isinstance(subscript.index_type, IntType)
    assert isinstance(subscript.result_type, IntType)
    slice_fact = module.expression_instruction(sliced.init_expr, SliceInstruction)
    assert slice_fact.receiver is sliced.init_expr.obj
    assert slice_fact.bounds == (sliced.init_expr.start, None, sliced.init_expr.step)
    assert isinstance(slice_fact.bound_types[0], IntType)
    assert slice_fact.bound_types[1] is None
    assert isinstance(slice_fact.bound_types[2], VoidType)
    assert slice_fact.result_type is slice_fact.receiver_type
    reservoir = module.expression_instruction(
        selected.init_expr, ReservoirComprehensionInstruction
    )
    first, second = reservoir.clauses
    assert (first.variable, second.variable) == ("row", "column")
    assert first.iterable is selected.init_expr.iterable
    assert first.condition is selected.init_expr.condition
    assert isinstance(first.condition_type, BoolType)
    assert second.condition is second.condition_type is None
    for clause in reservoir.clauses:
        assert isinstance(clause.iterable_type, ReservoirType)
        assert isinstance(clause.element_type, IntType)
    assert reservoir.projection is selected.init_expr.projection
    assert isinstance(reservoir.result_type.inner_type, IntType)
    dictionary = module.expression_instruction(
        mapping.init_expr, DictComprehensionInstruction
    )
    assert dictionary.key is mapping.init_expr.key
    assert dictionary.value is mapping.init_expr.value
    assert isinstance(dictionary.clauses[0].element_type, StringType)
    assert isinstance(dictionary.result_type, DictType)
    assert isinstance(dictionary.result_type.key_type, StringType)
    assert isinstance(dictionary.result_type.value_type, IntType)


@pytest.mark.parametrize("wrong_kind", [False, True], ids=["missing", "wrong-kind"])
@pytest.mark.parametrize(
    "kind",
    [
        MemberInstruction,
        IndexInstruction,
        SliceInstruction,
        ReservoirComprehensionInstruction,
        DictComprehensionInstruction,
    ],
)
def test_collection_expression_requires_a_matching_checked_record(
    monkeypatch, kind, wrong_kind
):
    module, source = _make_collection_ir()
    records = dict(module.expression_instructions)
    key = next(key for key, fact in records.items() if isinstance(fact, kind))
    if wrong_kind:
        records[key] = next(
            fact for fact in records.values() if not isinstance(fact, kind)
        )
    else:
        del records[key]
    changed = replace(module, expression_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)
    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(module.program, source, "when true => ALLOW\n")


def test_collection_expression_emission_uses_checked_operands(monkeypatch):
    module, source = _make_collection_ir()
    _, _, _, member, index, sliced, selected, mapping = module.program.stmts
    field = module.expression_instruction(member.init_expr, MemberInstruction)
    subscript = module.expression_instruction(index.init_expr, IndexInstruction)
    slice_fact = module.expression_instruction(sliced.init_expr, SliceInstruction)
    reservoir = module.expression_instruction(
        selected.init_expr, ReservoirComprehensionInstruction
    )
    dictionary = module.expression_instruction(
        mapping.init_expr, DictComprehensionInstruction
    )
    start, stop, step = slice_fact.bounds
    assert start is not None
    first, second = reservoir.clauses
    replacements = {
        id(member.init_expr): replace(field, member="checked_field"),
        id(index.init_expr): replace(
            subscript, index=replace(subscript.index, value=23)
        ),
        id(sliced.init_expr): replace(
            slice_fact, bounds=(replace(start, value=29), stop, step)
        ),
        id(selected.init_expr): replace(
            reservoir,
            clauses=(replace(first, condition=None, condition_type=None), second),
            projection=replace(start, value=31),
        ),
        id(mapping.init_expr): replace(
            dictionary, value=replace(dictionary.value, value=37)
        ),
    }
    records = dict(module.expression_instructions)
    records.update(replacements)
    changed = replace(module, expression_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)
    artifact = cli._compile_governed_js(module.program, source, "when true => ALLOW\n")
    assert '"checked_field"' in artifact
    assert "__get(" in artifact and ", 23n)" in artifact
    assert "__slice(" in artifact and ", 29n)" in artifact
    assert "__items.push((__step(" in artifact and ", 31n)" in artifact
    assert '__binary(">",' not in artifact
    assert ", 37n)" in artifact and ", 17n)" not in artifact


def test_collection_evaluation_order_matches_on_both_hosts(tmp_path):
    source = """struct Cell { value: Int }
drink mut trace: String = ""
glass cell() -> Cell { trace = trace + "M"; return Cell(12) }
glass items() -> Reservoir[Int] { trace = trace + "R"; return [3, 4, 5] }
glass mark(label: String, result: Int) -> Int {
    trace = trace + label
    return result
}
pour cell().value
pour items()[mark("I", 1)]
pour items()[mark("L", 0):mark("H", 3):mark("T", 2)]
pour [mark("P", value) for n in items() thirsty mark("F", n) == 4 for value in [n]]
drink table = {"key": mark("V", n) for n in [1]}
pour table["key"]
pour trace
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="12\n4\n[3, 5]\n[4]\n1\nMRIRLHTRFFPFV\n",
    )


_CONSTRUCTION_EXPRESSIONS = """drink items: Reservoir[Int] = [2, 3]
drink mapping: Dict[String, Int] = {"value": 5}
drink success: Result[Int, String] = result ok(7)
drink missing: Quenched[Int] = quenched()
drink explicit_none: Quenched[Int] = quenched(none)
drink present: Quenched[Int] = quenched(9)
drink extracted = condense present
"""


def _make_construction_ir():
    program, errors, source = cli._parse_source(_CONSTRUCTION_EXPRESSIONS)
    assert not errors, errors
    return check_module_ir(program), source


def test_construction_expression_records_intrinsic_types_and_operands():
    module, _ = _make_construction_ir()
    items, mapping, success, missing, explicit_none, present, extracted = (
        module.program.stmts
    )
    reservoir = module.expression_instruction(
        items.init_expr, ReservoirLiteralInstruction
    )
    assert reservoir.elements == tuple(items.init_expr.elements)
    assert all(isinstance(item, IntType) for item in reservoir.element_types)
    assert isinstance(reservoir.result_type.inner_type, IntType)
    dictionary = module.expression_instruction(
        mapping.init_expr, DictLiteralInstruction
    )
    (entry,) = dictionary.entries
    assert (entry.key, entry.value) == mapping.init_expr.items[0]
    assert isinstance(entry.key_type, StringType)
    assert isinstance(entry.value_type, IntType)
    assert isinstance(dictionary.result_type.key_type, StringType)
    assert isinstance(dictionary.result_type.value_type, IntType)
    result = module.expression_instruction(success.init_expr, ResultLiteralInstruction)
    assert result.is_ok and result.value is success.init_expr.value
    assert isinstance(result.result_type, ResultType)
    assert isinstance(result.result_type.ok_type, IntType)
    empty = module.expression_instruction(missing.init_expr, QuenchedLiteralInstruction)
    assert empty.value is empty.value_type is None
    nil = module.expression_instruction(
        explicit_none.init_expr, QuenchedLiteralInstruction
    )
    assert nil.value is explicit_none.init_expr.value
    assert isinstance(nil.value_type, VoidType)
    optional = module.expression_instruction(
        present.init_expr, QuenchedLiteralInstruction
    )
    assert optional.type_tag == present.init_expr.type_param
    assert optional.value is present.init_expr.value
    assert isinstance(optional.value_type, IntType)
    assert isinstance(optional.result_type.inner_type, AnyType)
    condense = module.expression_instruction(extracted.init_expr, CondenseInstruction)
    assert condense.target is extracted.init_expr.target
    assert isinstance(condense.target_type, QuenchedType)
    assert isinstance(condense.target_type.inner_type, IntType)
    assert not isinstance(condense.result_type, IntType)


@pytest.mark.parametrize(
    "kind",
    [
        ReservoirLiteralInstruction,
        DictLiteralInstruction,
        ResultLiteralInstruction,
        QuenchedLiteralInstruction,
        CondenseInstruction,
    ],
)
@pytest.mark.parametrize("wrong_kind", [False, True], ids=["missing", "wrong-kind"])
def test_construction_expression_requires_a_matching_checked_record(
    monkeypatch, kind, wrong_kind
):
    module, source = _make_construction_ir()
    records = dict(module.expression_instructions)
    key = next(key for key, fact in records.items() if isinstance(fact, kind))
    if wrong_kind:
        records[key] = next(
            fact for fact in records.values() if not isinstance(fact, kind)
        )
    else:
        del records[key]
    changed = replace(module, expression_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)
    with pytest.raises(
        ValueError, match=f"Missing checked {kind.__name__} instruction"
    ):
        cli._compile_governed_js(module.program, source, "when true => ALLOW\n")


def test_construction_expression_emission_uses_checked_operands(monkeypatch):
    module, source = _make_construction_ir()
    items, mapping, success, _, _, present, extracted = module.program.stmts
    reservoir = module.expression_instruction(
        items.init_expr, ReservoirLiteralInstruction
    )
    dictionary = module.expression_instruction(
        mapping.init_expr, DictLiteralInstruction
    )
    result = module.expression_instruction(success.init_expr, ResultLiteralInstruction)
    optional = module.expression_instruction(
        present.init_expr, QuenchedLiteralInstruction
    )
    condensation = module.expression_instruction(
        extracted.init_expr, CondenseInstruction
    )
    (entry,) = dictionary.entries
    first, second = reservoir.elements
    records = dict(module.expression_instructions)
    records.update(
        {
            id(items.init_expr): replace(
                reservoir, elements=(replace(first, value=71), second)
            ),
            id(mapping.init_expr): replace(
                dictionary,
                entries=(replace(entry, value=replace(entry.value, value=73)),),
            ),
            id(success.init_expr): replace(
                result, is_ok=False, value=replace(result.value, value=75)
            ),
            id(present.init_expr): replace(optional, type_tag="checked-tag"),
            id(extracted.init_expr): replace(
                condensation, target=replace(first, value=79)
            ),
        }
    )
    changed = replace(module, expression_instructions=MappingProxyType(records))
    monkeypatch.setattr(checked_ir, "check_module_ir", lambda _program: changed)
    artifact = cli._compile_governed_js(module.program, source, "when true => ALLOW\n")
    assert ", 71n)" in artifact
    assert ", 73n)" in artifact
    assert "__makeResult(false," in artifact and ", 75n)" in artifact
    assert """['type', "checked-tag"]""" in artifact
    line, column = first.span[:2]
    assert f"__condense((__step('{line}:{column}'), 79n))" in artifact


def test_construction_evaluation_keeps_order_and_skips_unadmitted_values(tmp_path):
    source = """drink mut trace: String = ""
glass mark(label: String, value: Int) -> Int {
    trace = trace + label
    return value
}
glass key(label: String) -> String { trace = trace + label; return "key" }
drink items = [mark("A", 3), mark("B", 4)]
drink mapping = {key("C"): mark("D", 5)}
spillage {
    drink duplicate = {key("E"): mark("F", 6), key("G"): mark("skipped", 7)}
} error { trace = trace + "H" }
drink good = result ok(mark("I", 8))
drink bad = result err(mark("J", 9))
drink optional = quenched(mark("K", 10))
pour items[1]
pour mapping["key"]
pour good.unwrap()
pour bad.unwrap_error()
pour condense optional
pour condense {"value": mark("L", 11)}
pour trace
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="4\n5\n8\n9\n10\n11\nABCDEFGHIJKL\n",
    )

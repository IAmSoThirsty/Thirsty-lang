"""Checked type and effect facts consumed during governed Node lowering."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TypeVar

from utf.thirsty_lang.ast import Expr, Program, Stmt
from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.control_flow_instructions import ControlFlowInstruction
from utf.thirsty_lang.effect_bounds import EffectBound
from utf.thirsty_lang.effect_instructions import EffectInstruction
from utf.thirsty_lang.expression_instructions import ExpressionInstruction
from utf.thirsty_lang.invocation_instructions import InvocationInstruction
from utf.thirsty_lang.typesys import ModuleType, Type
from utf.thirsty_lang.write_instructions import WriteInstruction

InstructionT = TypeVar("InstructionT", bound=EffectInstruction)
InvocationT = TypeVar("InvocationT", bound=InvocationInstruction)
ControlFlowT = TypeVar("ControlFlowT", bound=ControlFlowInstruction)
WriteT = TypeVar("WriteT", bound=WriteInstruction)
ExpressionT = TypeVar("ExpressionT", bound=ExpressionInstruction)


@dataclass(frozen=True)
class CheckedModuleIR:
    """One checked program and the facts local to its declaration identities."""

    program: Program
    exports: ModuleType
    annotations: Mapping[tuple[int, str], Type]
    effect_bounds: Mapping[int, EffectBound | None]
    effect_instructions: Mapping[int, EffectInstruction]
    invocation_instructions: Mapping[int, InvocationInstruction]
    control_flow_instructions: Mapping[int, ControlFlowInstruction]
    write_instructions: Mapping[int, WriteInstruction]
    expression_instructions: Mapping[int, ExpressionInstruction]

    def resolve_annotation(self, node: Stmt | Expr, spelling: str) -> Type:
        try:
            return self.annotations[id(node), spelling]
        except KeyError:
            raise ValueError(
                f"Missing checked type for annotation {spelling!r}"
            ) from None

    def declared_effects(self, node: Stmt | Expr) -> EffectBound | None:
        try:
            return self.effect_bounds[id(node)]
        except KeyError:
            raise ValueError("Missing checked callable effect declaration") from None

    def effect_instruction(self, node: Stmt, kind: type[InstructionT]) -> InstructionT:
        instruction = self.effect_instructions.get(id(node))
        if not isinstance(instruction, kind):
            raise ValueError(
                f"Missing checked {kind.__name__} instruction at "
                f"{node.span[0]}:{node.span[1]}"
            )
        return instruction

    def invocation_instruction(
        self, node: Expr, kind: type[InvocationT]
    ) -> InvocationT:
        instruction = self.invocation_instructions.get(id(node))
        if not isinstance(instruction, kind):
            raise ValueError(
                f"Missing checked {kind.__name__} instruction at "
                f"{node.span[0]}:{node.span[1]}"
            )
        return instruction

    def expression_instruction(
        self, node: Expr, kind: type[ExpressionT]
    ) -> ExpressionT:
        instruction = self.expression_instructions.get(id(node))
        if not isinstance(instruction, kind):
            raise ValueError(
                f"Missing checked {kind.__name__} instruction at "
                f"{node.span[0]}:{node.span[1]}"
            )
        return instruction

    def control_flow_instruction(
        self, node: Stmt, kind: type[ControlFlowT]
    ) -> ControlFlowT:
        instruction = self.control_flow_instructions.get(id(node))
        if not isinstance(instruction, kind):
            raise ValueError(
                f"Missing checked {kind.__name__} instruction at "
                f"{node.span[0]}:{node.span[1]}"
            )
        return instruction

    def write_instruction(self, node: Stmt, kind: type[WriteT]) -> WriteT:
        instruction = self.write_instructions.get(id(node))
        if not isinstance(instruction, kind):
            raise ValueError(
                f"Missing checked {kind.__name__} instruction at "
                f"{node.span[0]}:{node.span[1]}"
            )
        return instruction


def check_module_ir(
    program: Program,
    *,
    name: str = "<entry>",
    source_imports: dict[int, ModuleType] | None = None,
) -> CheckedModuleIR:
    """Check a module once and hand its resolved facts to the backend."""
    annotations: dict[tuple[int, str], Type] = {}
    effect_bounds: dict[int, EffectBound | None] = {}
    effect_instructions: dict[int, EffectInstruction] = {}
    invocation_instructions: dict[int, InvocationInstruction] = {}
    control_flow_instructions: dict[int, ControlFlowInstruction] = {}
    write_instructions: dict[int, WriteInstruction] = {}
    expression_instructions: dict[int, ExpressionInstruction] = {}
    checker = Checker(
        source_imports=source_imports,
        resolved_annotations=annotations,
        callable_effects=effect_bounds,
        effect_instructions=effect_instructions,
        invocation_instructions=invocation_instructions,
        control_flow_instructions=control_flow_instructions,
        write_instructions=write_instructions,
        expression_instructions=expression_instructions,
    )
    diagnostics = checker.check_all(program)
    if diagnostics:
        details = "\n".join(
            f"{name}:{issue.span[0]}:{issue.span[1]}: {issue.format()}"
            for issue in diagnostics
        )
        raise ValueError(f"Source type check failed\n{details}")
    return CheckedModuleIR(
        program,
        checker.module_type(name),
        MappingProxyType(annotations),
        MappingProxyType(effect_bounds),
        MappingProxyType(effect_instructions),
        MappingProxyType(invocation_instructions),
        MappingProxyType(control_flow_instructions),
        MappingProxyType(write_instructions),
        MappingProxyType(expression_instructions),
    )

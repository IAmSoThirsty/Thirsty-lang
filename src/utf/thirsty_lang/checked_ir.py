"""Checked type and effect facts consumed during governed Node lowering."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from utf.thirsty_lang.ast import Expr, Program, Stmt
from utf.thirsty_lang.checker import Checker
from utf.thirsty_lang.effect_bounds import EffectBound
from utf.thirsty_lang.typesys import ModuleType, Type


@dataclass(frozen=True)
class CheckedModuleIR:
    """One checked program and the facts local to its declaration identities."""

    program: Program
    exports: ModuleType
    annotations: Mapping[tuple[int, str], Type]
    effect_bounds: Mapping[int, EffectBound | None]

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


def check_module_ir(
    program: Program,
    *,
    name: str = "<entry>",
    source_imports: dict[int, ModuleType] | None = None,
) -> CheckedModuleIR:
    """Check a module once and hand its resolved facts to the backend."""
    annotations: dict[tuple[int, str], Type] = {}
    effect_bounds: dict[int, EffectBound | None] = {}
    checker = Checker(
        source_imports=source_imports,
        resolved_annotations=annotations,
        callable_effects=effect_bounds,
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
    )

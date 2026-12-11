"""Checked instructions for explicit effects in generated Node programs."""

from dataclasses import dataclass
from typing import ClassVar

from utf.thirsty_lang.ast import Expr, Identifier
from utf.thirsty_lang.effect_bounds import Effect
from utf.thirsty_lang.typesys import StringType, Type


@dataclass(frozen=True, slots=True)
class WriteStdout:
    value: Expr
    value_type: Type
    effect: ClassVar[Effect] = ("write", "stdout")


@dataclass(frozen=True, slots=True)
class ReadStdin:
    target: Identifier
    target_type: Type
    result_type: ClassVar[StringType] = StringType()
    effect: ClassVar[Effect] = ("read", "stdin")


@dataclass(frozen=True, slots=True)
class ImportModule:
    requested_path: str
    binding: str
    result_type: Type

    @property
    def effect(self) -> Effect:
        return ("import", self.requested_path)


EffectInstruction = WriteStdout | ReadStdin | ImportModule

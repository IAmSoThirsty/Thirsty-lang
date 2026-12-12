"""Runtime identity and immutable field positions for enums that carry data."""

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from utf.thirsty_lang.governed_values import _NativeIdentity


class GuestEnum(Enum):
    """Plain guest variants use the same spelling inside and outside collections."""

    def __repr__(self) -> str:
        return str(self)


@dataclass(frozen=True, eq=False)
class EnumLayout:
    name: str
    fields: MappingProxyType[str, tuple[str, ...]]


@dataclass(frozen=True, eq=False, repr=False)
class EnumValue:
    layout: EnumLayout
    variant: str
    items: tuple[object, ...]
    native_identity: "_NativeIdentity"

    def __repr__(self) -> str:
        return f"{self.layout.name}.{self.variant}"

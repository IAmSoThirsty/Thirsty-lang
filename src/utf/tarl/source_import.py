"""Evidence identifying the checked source offered for an import."""

from dataclasses import asdict, dataclass, fields
from hashlib import sha256
from re import fullmatch


@dataclass(frozen=True, slots=True)
class SourceImportBinding:
    target_integrity: str
    source_integrity: str
    schema: str = "thirsty.source-import.v1"

    def __post_init__(self) -> None:
        if self.schema != "thirsty.source-import.v1":
            raise ValueError("Unsupported source import binding schema")
        for digest in (self.target_integrity, self.source_integrity):
            if type(digest) is not str or not fullmatch("sha256-[0-9a-f]{64}", digest):
                raise ValueError("Invalid source import integrity digest")

    @classmethod
    def for_target(cls, target: str, source_integrity: str) -> "SourceImportBinding":
        return cls(
            "sha256-" + sha256(target.encode("utf-8")).hexdigest(), source_integrity
        )

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: object) -> "SourceImportBinding":
        if type(value) is not dict or value.keys() != {
            item.name for item in fields(cls)
        }:
            raise ValueError("Invalid source import binding fields")
        return cls(**value)

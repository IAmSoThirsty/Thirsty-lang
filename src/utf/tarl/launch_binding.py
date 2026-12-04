"""Host-captured launch evidence for TARL decision proofs."""

from dataclasses import asdict, dataclass, fields
from re import fullmatch
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class LaunchBinding:
    """Content identifiers captured once for one ordinary governed launch."""

    host: str
    run_id: str
    runtime_integrity: str
    entry_integrity: str | None
    artifact_integrity: str | None
    lock_integrity: str | None
    schema: str = "thirsty.launch.v1"

    def __post_init__(self) -> None:
        if self.schema != "thirsty.launch.v1" or self.host not in ("reference", "node"):
            raise ValueError("Unsupported launch binding schema or host")
        if type(self.run_id) is not str or not fullmatch("[0-9a-f]{32}", self.run_id):
            raise ValueError("Invalid launch run identifier")
        if self.host == "reference":
            if self.entry_integrity is None or self.artifact_integrity is not None:
                raise ValueError("A reference launch requires entry source integrity")
        elif self.artifact_integrity is None:
            raise ValueError("A Node launch requires verified artifact integrity")
        if self.runtime_integrity is None:
            raise ValueError("A launch requires runtime integrity")
        for digest in (
            self.runtime_integrity,
            self.entry_integrity,
            self.artifact_integrity,
            self.lock_integrity,
        ):
            if digest is not None and (
                type(digest) is not str or not fullmatch("sha256-[0-9a-f]{64}", digest)
            ):
                raise ValueError("Invalid launch integrity digest")

    @classmethod
    def new(
        cls,
        host: str,
        runtime: str,
        *,
        entry: str | None = None,
        artifact: str | None = None,
        lock: str | None = None,
    ) -> "LaunchBinding":
        return cls(host, uuid4().hex, runtime, entry, artifact, lock)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: object) -> "LaunchBinding":
        if type(value) is not dict or value.keys() != {
            item.name for item in fields(cls)
        }:
            raise ValueError("Invalid launch binding fields")
        return cls(**value)

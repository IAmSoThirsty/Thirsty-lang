"""A bounded file configuration and capture evidence for managed shields."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_bytes

from utf.thirsty_lang.js_input import file_parts, open_canonical_input

MAX_SHIELD_FILE_BYTES = 1_048_576
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class ShieldFile:
    """Host-provisioned UTF-8 snapshot specification; construction performs no I/O."""

    root: Path
    relative_path: str
    expected_sha256: str = field(repr=False)
    max_bytes: int = MAX_SHIELD_FILE_BYTES
    nonce: bytes = field(default_factory=lambda: token_bytes(32), repr=False)
    canonical_path: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        root = Path(self.root)
        if (
            not root.is_absolute()
            or ".." in root.parts
            or root.anchor.startswith(("\\\\", "//"))
        ):
            raise ValueError("shield file root must be an absolute local path")
        if (
            type(self.max_bytes) is not int
            or not 1 <= self.max_bytes <= MAX_SHIELD_FILE_BYTES
        ):
            raise ValueError("shield file byte limit is out of range")
        if type(self.expected_sha256) is not str or not _SHA256.fullmatch(
            self.expected_sha256
        ):
            raise ValueError(
                "shield file requires an expected lowercase SHA-256 digest"
            )
        if type(self.nonce) is not bytes or len(self.nonce) != 32:
            raise ValueError("shield file nonce must be exactly 32 private bytes")
        target = str(root.joinpath(*file_parts(self.relative_path)))
        if len(target.encode("utf-8")) > 4096:
            raise ValueError("shield file path exceeds the byte limit")
        object.__setattr__(self, "root", root)
        object.__setattr__(self, "canonical_path", target)

    @property
    def read_target(self) -> str:
        """Exact target for TARL file-read policy."""
        return f"thirst::fs.read_file:{self.canonical_path}"

    def commitment(self) -> str:
        """Commit to exact path, bytes and limit without exposing the private nonce."""
        binding = json.dumps(
            (self.canonical_path, self.expected_sha256, self.max_bytes),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(
            b"thirsty.shield.file.v1\0" + self.nonce + binding
        ).hexdigest()


def capture(spec: ShieldFile) -> bytes:
    """Read the authorized held file once and verify the exact immutable snapshot."""
    with open_canonical_input(spec.canonical_path) as stream:
        data = stream.read(spec.max_bytes + 1)
    if len(data) > spec.max_bytes:
        raise ValueError("shield file exceeds its byte limit")
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), spec.expected_sha256):
        raise ValueError("shield file differs from its signed snapshot")
    data.decode("utf-8", errors="strict")
    return data


def record_admission(
    db: sqlite3.Connection,
    intent_id: str,
    run_id: str,
    generation: str,
    scope_hash: str,
) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS shield_file_admissions ("
        "sequence INTEGER PRIMARY KEY, intent_id TEXT NOT NULL UNIQUE, "
        "run_id TEXT NOT NULL, generation TEXT NOT NULL, scope_hash TEXT NOT NULL, "
        "admitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "outcome TEXT NOT NULL DEFAULT 'unknown' "
        "CHECK (outcome IN ('unknown', 'captured', 'withheld')))"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS shield_run_file_admissions "
        "ON shield_file_admissions(run_id, sequence)"
    )
    db.execute(
        "INSERT INTO shield_file_admissions (intent_id, run_id, generation, scope_hash) "
        "VALUES (?, ?, ?, ?)",
        (intent_id, run_id, generation, scope_hash),
    )


def confirm_capture(db: sqlite3.Connection, intent_id: str, outcome: str) -> None:
    db.execute(
        "UPDATE shield_file_admissions SET outcome = ? WHERE intent_id = ?",
        (outcome, intent_id),
    )


def capture_summary(
    db: sqlite3.Connection, run_id: str
) -> tuple[dict[str, object] | None, int]:
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'shield_file_admissions'"
    ).fetchone():
        return None, 0
    latest = db.execute(
        "SELECT intent_id, generation, scope_hash, admitted_at, outcome "
        "FROM shield_file_admissions WHERE run_id = ? ORDER BY sequence DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    unconfirmed = db.execute(
        "SELECT COUNT(*) FROM shield_file_admissions WHERE run_id = ? AND outcome = 'unknown'",
        (run_id,),
    ).fetchone()[0]
    return (dict(latest) if latest is not None else None), unconfirmed

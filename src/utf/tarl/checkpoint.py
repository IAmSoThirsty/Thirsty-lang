"""Signed read checkpoints for the TARL decision-proof archive."""

import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from re import fullmatch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.context import canonical_context_bytes, load_context_json
from utf.tarl.keystore import KEY_FORMAT, ROLE_AUDIT_CHECKPOINT

_FORMAT = "tarl.audit-checkpoint.v1"
_DOMAIN = b"TARL-AUDIT-CHECKPOINT\x00"
_PUBLIC_FIELDS = {"format", "alg", "key_id", "role", "created_at", "public_key"}
_MAX_INPUT = 4096


def _identifier(value: object) -> bool:
    return (
        type(value) is str
        and fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value) is not None
    )


def _read_document(path: Path, *, private: bool = False) -> bytes:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Checkpoint and key inputs must be regular files")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        mode = os.fstat(stream.fileno()).st_mode
        if not stat.S_ISREG(mode):
            raise ValueError("Checkpoint and key inputs must be regular files")
        if private and os.name == "posix" and stat.S_IMODE(mode) & 0o077:
            raise ValueError(
                "Private checkpoint key requires owner-only file permissions"
            )
        raw = stream.read(_MAX_INPUT + 1)
    if len(raw) > _MAX_INPUT:
        raise ValueError("Checkpoint or key input exceeds its size limit")
    return raw


@dataclass(frozen=True)
class AuditCheckpoint:
    archive_id: str
    head: str
    records: int
    key_id: str

    def __post_init__(self) -> None:
        if (
            not _identifier(self.archive_id)
            or not _identifier(self.key_id)
            or type(self.records) is not int
            or not 0 <= self.records < 2**63
            or type(self.head) is not str
            or fullmatch(r"sha256:[0-9a-f]{64}", self.head) is None
        ):
            raise ValueError("Invalid signed audit checkpoint fields")

    def payload(self) -> dict:
        return {"format": _FORMAT, **asdict(self)}

    def signing_bytes(self) -> bytes:
        return _DOMAIN + canonical_context_bytes(self.payload())


def _checkpoint_key(path: Path, *, private: bool) -> dict:
    key = load_context_json(_read_document(path, private=private).decode("utf-8"))
    fields = _PUBLIC_FIELDS | ({"private_key"} if private else set())
    if (
        type(key) is not dict
        or key.keys() != fields
        or key["format"] != KEY_FORMAT
        or key["alg"] != "ed25519"
        or key["role"] != ROLE_AUDIT_CHECKPOINT
        or not _identifier(key["key_id"])
        or type(key["public_key"]) is not str
        or fullmatch(r"[0-9a-f]{64}", key["public_key"]) is None
        or (
            private
            and (
                type(key["private_key"]) is not str
                or fullmatch(r"[0-9a-f]{64}", key["private_key"]) is None
            )
        )
    ):
        raise ValueError("Expected a TARL audit-checkpoint key of the requested kind")
    return key


def sign_archive_checkpoint(db: Path, archive_id: str, private_key: Path) -> dict:
    if not _identifier(archive_id):
        raise ValueError("Invalid audit archive identifier")
    key = _checkpoint_key(private_key, private=True)
    signer = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(key["private_key"]))
    if signer.public_key().public_bytes_raw().hex() != key["public_key"]:
        raise ValueError("Checkpoint key halves do not match")
    with TarlAuditArchive(str(db), create=False, read_only=True) as archive:
        head, records = archive.verified_head()
    checkpoint = AuditCheckpoint(archive_id, head, records, key["key_id"])
    return {
        **checkpoint.payload(),
        "signature": signer.sign(checkpoint.signing_bytes()).hex(),
    }


def read_audit_checkpoint(
    path: Path, *, public_key: Path | None = None, archive_id: str | None = None
) -> tuple[str, int | None]:
    """Read an operator-trusted plain head or authenticate an explicit signed one."""
    raw = _read_document(path)
    if public_key is None and archive_id is None:
        head = raw.decode("ascii").strip()
        if fullmatch(r"sha256:[0-9a-f]{64}", head) is None:
            raise ValueError("Invalid trusted TARL checkpoint")
        return head, None
    if public_key is None or not _identifier(archive_id):
        raise ValueError(
            "Signed checkpoint verification requires a public key and archive ID"
        )
    document = load_context_json(raw.decode("utf-8"))
    if (
        type(document) is not dict
        or document.keys()
        != {"format", "archive_id", "head", "records", "key_id", "signature"}
        or document["format"] != _FORMAT
        or type(document["signature"]) is not str
        or fullmatch(r"[0-9a-f]{128}", document["signature"]) is None
    ):
        raise ValueError("Invalid signed audit checkpoint envelope")
    checkpoint = AuditCheckpoint(
        document["archive_id"],
        document["head"],
        document["records"],
        document["key_id"],
    )
    key = _checkpoint_key(public_key, private=False)
    if checkpoint.archive_id != archive_id or checkpoint.key_id != key["key_id"]:
        raise ValueError("Signed checkpoint archive or key identifier does not match")
    verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key["public_key"]))
    try:
        verifier.verify(
            bytes.fromhex(document["signature"]), checkpoint.signing_bytes()
        )
    except InvalidSignature:
        raise ValueError("Invalid audit checkpoint signature") from None
    return checkpoint.head, checkpoint.records

"""Detached release signatures for exact, governed Node artifact bytes."""

import hashlib
import os
import re
import stat
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.exceptions import InvalidSignature

from utf.tarl.context import canonical_context_bytes, load_context_json
from utf.tarl.keystore import KEY_FORMAT, ROLE_ARTIFACT_SIGNER, KeyFile

_FORMAT = "thirsty.node-artifact-signature/v1"
_DOMAIN = b"THIRSTY-NODE-ARTIFACT\x00"
_KEY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_SIGNATURE = re.compile(r"[0-9a-f]{128}")
_KEY_FIELDS = {"format", "alg", "key_id", "role", "created_at", "public_key"}
_METADATA_LIMIT = 4096
MAX_SIGNED_ARTIFACT_BYTES = 64 * 1024 * 1024


def signature_path(artifact: Path) -> Path:
    return artifact.with_suffix(artifact.suffix + ".sig.json")


def _read_regular(path: Path, limit: int, *, private: bool = False) -> bytes:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Artifact signature inputs must be regular files")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        mode = os.fstat(stream.fileno()).st_mode
        if not stat.S_ISREG(mode):
            raise ValueError("Artifact signature inputs must be regular files")
        if private and os.name == "posix" and stat.S_IMODE(mode) & 0o077:
            raise ValueError(
                "Private artifact signing key requires owner-only permissions"
            )
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Artifact signature input exceeds its byte limit")
    return data


def read_signed_artifact(path: Path) -> bytes:
    return _read_regular(path, MAX_SIGNED_ARTIFACT_BYTES)


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _artifact_key(path: Path, *, private: bool) -> KeyFile:
    raw = _read_regular(path, _METADATA_LIMIT, private=private)
    try:
        data = load_context_json(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid artifact signing key document") from exc
    fields = _KEY_FIELDS | ({"private_key"} if private else set())
    if (
        type(data) is not dict
        or data.keys() != fields
        or data["format"] != KEY_FORMAT
        or data["alg"] != "ed25519"
        or data["role"] != ROLE_ARTIFACT_SIGNER
        or not _matches(_KEY_ID, data["key_id"])
        or not _matches(_DIGEST, data["public_key"])
        or (private and not _matches(_DIGEST, data["private_key"]))
    ):
        raise ValueError(
            "Expected an Ed25519 artifact-signer key of the requested kind"
        )
    return KeyFile(
        data["key_id"],
        ROLE_ARTIFACT_SIGNER,
        data["public_key"],
        data.get("private_key", ""),
    )


def load_artifact_verifier(path: Path) -> KeyFile:
    """Read a pinned public artifact-verification key."""
    return _artifact_key(path, private=False)


def _digest(code: bytes) -> str:
    if not 1 <= len(code) <= MAX_SIGNED_ARTIFACT_BYTES:
        raise ValueError("Signed artifact must be nonempty and at most 64 MiB")
    return hashlib.sha256(code).hexdigest()


def load_artifact_signer(path: Path) -> KeyFile:
    """Read a private signing key and verify that both halves match."""
    key = _artifact_key(path, private=True)
    if key.private_key().public_key().public_bytes_raw() != key.public_bytes():
        raise ValueError("Artifact signing key halves do not match")
    return key


def prepare_signature(code: bytes, private_key: Path) -> bytes:
    """Sign the exact compiled bytes before emitting any signed build outputs."""
    key = load_artifact_signer(private_key)
    signer = key.private_key()
    payload = {"format": _FORMAT, "key_id": key.key_id, "sha256": _digest(code)}
    signature = signer.sign(_DOMAIN + canonical_context_bytes(payload))
    return canonical_context_bytes({**payload, "signature": signature.hex()}) + b"\n"


def publish_signature(artifact: Path, signature: bytes) -> Path:
    """Replace the public sidecar only after its complete contents are staged."""
    destination = signature_path(artifact)
    with TemporaryDirectory(
        prefix=".thirsty-signature-", dir=destination.parent
    ) as stage:
        pending = Path(stage) / "signature.json"
        pending.write_bytes(signature)
        pending.replace(destination)
    return destination


def verify_signature(
    artifact: Path, trusted_key: Path, *, captured_code: bytes | None = None
) -> dict[str, str]:
    """Verify exact bytes with a public key selected independently of the sidecar."""
    return verify_signature_with_key(
        artifact, load_artifact_verifier(trusted_key), captured_code=captured_code
    )


def verify_signature_with_key(
    artifact: Path, key: KeyFile, *, captured_code: bytes | None = None
) -> dict[str, str]:
    """Verify using public key material already selected by a trusted host."""
    if key.has_private or key.role != ROLE_ARTIFACT_SIGNER:
        raise ValueError("Expected a public Ed25519 artifact-signer key")
    raw = _read_regular(signature_path(artifact), _METADATA_LIMIT)
    document = load_context_json(raw.decode("utf-8"))
    if (
        type(document) is not dict
        or document.keys() != {"format", "key_id", "sha256", "signature"}
        or document["format"] != _FORMAT
        or not _matches(_KEY_ID, document["key_id"])
        or not _matches(_DIGEST, document["sha256"])
        or not _matches(_SIGNATURE, document["signature"])
    ):
        raise ValueError("Invalid governed Node artifact signature envelope")
    if key.key_id != document["key_id"]:
        raise ValueError("Artifact signer does not match the trusted key ID")
    code = read_signed_artifact(artifact) if captured_code is None else captured_code
    digest = _digest(code)
    if digest != document["sha256"]:
        raise ValueError("Artifact bytes do not match the signed SHA-256")
    payload = {"format": _FORMAT, "key_id": key.key_id, "sha256": digest}
    try:
        key.public_key().verify(
            bytes.fromhex(document["signature"]),
            _DOMAIN + canonical_context_bytes(payload),
        )
    except InvalidSignature:
        raise ValueError("Invalid governed Node artifact signature") from None
    return payload

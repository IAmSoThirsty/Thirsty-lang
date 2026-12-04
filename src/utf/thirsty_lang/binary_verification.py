"""Offline verification of archived TARL admission for immutable binary input."""

from datetime import datetime
from hashlib import sha256
from pathlib import Path
from re import fullmatch, search
from typing import Any

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.checkpoint import read_audit_checkpoint
from utf.tarl.context import load_context_json, prepare_context
from utf.tarl.keystore import KEY_FORMAT, ROLE_PROOF_SIGNER
from utf.tarl.verifier import ProofVerifier, positive_context_authority_admissible
from utf.thirsty_lang.governed_values import (
    MAX_BINARY_BYTES,
    MAX_DEPTH,
    MAX_NODES,
    MAX_UTF8_BYTES,
    governed_call_context,
    project_governed_context,
)
from utf.thirsty_lang.js_input import open_canonical_input
from utf.thirsty_lang.lexer import is_identifier_spelling
from utf.thirsty_lang.source_limits import normalize_source

_MAX_CALL_FILE_BYTES = 20 * MAX_UTF8_BYTES


def _read_regular_file(path: Path, limit: int) -> bytes:
    with open_canonical_input(str(path.resolve(strict=True))) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Verification input exceeds its byte limit")
    return data


def _slot(container: Any, token: str) -> str | int:
    if type(container) is dict and token in container:
        return token
    if (
        type(container) is list
        and len(token) <= len(str(len(container)))
        and fullmatch(r"0|[1-9][0-9]*", token) is not None
    ):
        index = int(token)
        if index < len(container):
            return index
    raise ValueError("JSON Pointer does not select an existing argument value")


def _argument_slot(
    arguments: dict[str, Any], pointer: str
) -> tuple[int, Any, str | int]:
    if (
        type(pointer) is not str
        or not pointer.startswith("/")
        or pointer.count("/") > MAX_DEPTH
        or search(r"~(?![01])", pointer) is not None
    ):
        raise ValueError("Invalid argument JSON Pointer")
    tokens = [
        token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")
    ]
    parent: Any = arguments
    for token in tokens[:-1]:
        parent = parent[_slot(parent, token)]
    return len(tokens), parent, _slot(parent, tokens[-1])


def _tuple_slots(
    arguments: dict[str, Any], pointers: Any
) -> list[tuple[int, Any, str | int]]:
    """Validate each original array and order conversions from leaves to root."""
    if type(pointers) is not list or len(pointers) > MAX_NODES:
        raise ValueError("tuple_paths must be a bounded list of JSON Pointers")
    seen = set()
    slots = []
    for pointer in pointers:
        depth, parent, key = _argument_slot(arguments, pointer)
        if pointer in seen:
            raise ValueError("Duplicate JSON Pointer in tuple_paths")
        seen.add(pointer)
        value = parent[key]
        if type(value) is not list:
            raise ValueError("Each tuple_paths pointer must select a JSON array")
        if len(value) > MAX_NODES:
            raise ValueError("Tuple array exceeds the governed node budget")
        slots.append((depth, parent, key))
    return sorted(slots, key=lambda slot: slot[0], reverse=True)


def _apply_binary_inputs(
    arguments: dict[str, Any], files: list[tuple[str, Path]]
) -> None:
    if not files:
        raise ValueError("Supply at least one binary argument file")
    remaining = MAX_BINARY_BYTES
    for pointer, path in files:
        _, parent, key = _argument_slot(arguments, pointer)
        if parent[key] is not None:
            raise ValueError(
                "Each binary pointer must select a distinct null placeholder"
            )
        data = _read_regular_file(path, remaining)
        remaining -= len(data)
        parent[key] = data


def _expected_context(call_file: Path, files: list[tuple[str, Path]]) -> dict[str, Any]:
    call = load_context_json(
        _read_regular_file(call_file, _MAX_CALL_FILE_BYTES).decode("utf-8")
    )
    if type(call) is not dict or call.keys() - {"tuple_paths"} != {
        "action",
        "authority",
        "arguments",
    }:
        raise ValueError(
            "Expected action, authority, arguments and optional tuple_paths in the call file"
        )
    action, authority, arguments = call["action"], call["authority"], call["arguments"]
    if not is_identifier_spelling(action):
        raise ValueError("Invalid governed function action in the call file")
    if type(authority) is not dict or authority.keys() != {
        "subject",
        "authenticated",
        "grants",
    }:
        raise ValueError("Expected subject, authenticated and grants in call authority")
    subject, authenticated, grants = (
        authority["subject"],
        authority["authenticated"],
        authority["grants"],
    )
    if (
        type(subject) is not str
        or not subject.strip()
        or type(authenticated) is not bool
        or type(grants) is not list
        or any(type(grant) is not str or not grant.strip() for grant in grants)
        or (grants and not authenticated)
    ):
        raise ValueError("Invalid governed call authority")
    if (
        type(arguments) is not dict
        or "result" in arguments
        or any(not is_identifier_spelling(key) for key in arguments)
    ):
        raise ValueError("Expected named arguments in the call file")

    tuple_slots = _tuple_slots(arguments, call.get("tuple_paths", []))
    _apply_binary_inputs(arguments, files)
    for _, parent, key in tuple_slots:
        parent[key] = tuple(parent[key])

    # Derive all native metadata from reconstructed values with the same
    # projector used for live call admission on both hosts.
    authority_fields = project_governed_context(
        {
            "authority": subject,
            "authority_subject": subject,
            "authority_authenticated": authenticated,
            "authority_grants": grants,
        }
    )
    return governed_call_context(
        action, project_governed_context(arguments), authority_fields
    )


def _public_proof_keys(verifier: ProofVerifier, paths: tuple[Path, ...]) -> None:
    key_ids: set[str] = set()
    for path in paths:
        key = load_context_json(_read_regular_file(path, 4096).decode("utf-8"))
        if (
            type(key) is not dict
            or key.keys()
            != {"format", "key_id", "alg", "role", "created_at", "public_key"}
            or key["format"] != KEY_FORMAT
            or key["alg"] != "ed25519"
            or key["role"] != ROLE_PROOF_SIGNER
            or type(key["key_id"]) is not str
            or not key["key_id"].strip()
            or key["key_id"] in key_ids
            or type(key["public_key"]) is not str
            or fullmatch(r"[0-9a-f]{64}", key["public_key"]) is None
        ):
            raise ValueError("Expected distinct public Ed25519 proof-signer keys")
        key_ids.add(key["key_id"])
        verifier.add_ed25519_key(key["key_id"], bytes.fromhex(key["public_key"]))


def verify_binary_admission(
    *,
    audit_db: Path,
    checkpoint: Path,
    run_id: str,
    policy: Path,
    call: Path,
    files: list[tuple[str, Path]],
    ed25519_key_files: tuple[Path, ...] = (),
    checkpoint_key: Path | None = None,
    archive_id: str | None = None,
) -> dict[str, Any]:
    """Verify a historical admission and return its archive and launch identity."""
    if fullmatch(r"[0-9a-f]{32}", run_id) is None:
        raise ValueError("Invalid launch run identifier")
    head, records = read_audit_checkpoint(
        checkpoint, public_key=checkpoint_key, archive_id=archive_id
    )
    policy_source = normalize_source(
        _read_regular_file(policy, MAX_UTF8_BYTES).decode("utf-8")
    )
    policy_hash = "sha256:" + sha256(policy_source.encode("utf-8")).hexdigest()
    context = _expected_context(call, files)
    original_hash = prepare_context(context).original_context_hash
    with TarlAuditArchive(str(audit_db), create=False, read_only=True) as archive:
        admission = archive.admission_at_checkpoint(
            head,
            run_id=run_id,
            policy_hash=policy_hash,
            original_context_hash=original_hash,
            expected_records=records,
        )
    if admission is None:
        raise ValueError("No matching governed ALLOW in the trusted archive prefix")
    entry_hash, proof = admission
    verifier = ProofVerifier(require_signature=False, require_policy_source=True)
    _public_proof_keys(verifier, ed25519_key_files)
    evaluated_at = datetime.fromisoformat(proof.evaluated_at)
    if evaluated_at.tzinfo is None:
        raise ValueError("Archived proof has no timezone-aware evaluation time")
    result = verifier.verify(
        proof, policy_source=policy_source, expected_context=context, now=evaluated_at
    )
    if not result.valid or not positive_context_authority_admissible(proof):
        raise ValueError("Archived binary admission failed TARL proof verification")
    launch = proof.launch_binding
    if launch is None:
        raise ValueError("Archived binary admission has no launch binding")
    return {
        "verified": True,
        "entry_hash": entry_hash,
        "checkpoint": head,
        "policy_hash": policy_hash,
        "original_context_hash": original_hash,
        "launch": launch.to_dict(),
    }

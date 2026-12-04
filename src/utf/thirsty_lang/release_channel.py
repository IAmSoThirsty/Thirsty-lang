"""Operator-held admission for signed Node releases."""

from __future__ import annotations

import os
import re
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from utf.tarl.keystore import ROLE_ARTIFACT_SIGNER, KeyFile
from utf.thirsty_lang.artifact_signature import (
    load_artifact_verifier,
    verify_signature_with_key,
)

_APPLICATION_ID = 0x54524C31
_SCHEMA_VERSION = 1
_CHANNEL = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_STORE_ID = re.compile(r"[0-9a-f]{32}")
_KEY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_MAX_GENERATION = (1 << 63) - 1

_SCHEMA = """
CREATE TABLE channel (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    store_id TEXT NOT NULL,
    name TEXT NOT NULL,
    key_id TEXT NOT NULL,
    public_key BLOB NOT NULL
);
CREATE TABLE approvals (
    generation INTEGER PRIMARY KEY CHECK (generation > 0),
    sha256 TEXT NOT NULL,
    restored_from INTEGER REFERENCES approvals(generation),
    CHECK (restored_from IS NULL OR restored_from < generation)
);
CREATE INDEX approval_digest ON approvals (sha256);
"""


@dataclass(frozen=True, slots=True)
class ReleaseState:
    channel: str
    store_id: str
    signer: str
    generation: int
    sha256: str | None
    restored_from: int | None


class ReleaseChannel:
    """A single local channel whose protected directory belongs to the operator."""

    def __init__(self, path: Path, channel: str) -> None:
        if not isinstance(channel, str) or _CHANNEL.fullmatch(channel) is None:
            raise ValueError("Invalid Node release channel name")
        self.path = path.absolute()
        self.channel = channel

    @classmethod
    def initialize(cls, path: Path, channel: str, signer: Path) -> ReleaseChannel:
        store = cls(path, channel)
        if store.path.exists() or store.path.is_symlink():
            raise ValueError("Node release store already exists")
        key = load_artifact_verifier(signer)
        store_id = uuid4().hex
        try:
            with TemporaryDirectory(
                prefix=".thirsty-node-release-", dir=store.path.parent
            ) as scratch:
                candidate = Path(scratch) / "release.sqlite3"
                with closing(sqlite3.connect(candidate)) as db, db:
                    db.execute("PRAGMA synchronous = EXTRA")
                    db.execute("PRAGMA foreign_keys = ON")
                    db.executescript(_SCHEMA)
                    db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
                    db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
                    db.execute(
                        "INSERT INTO channel VALUES (1, ?, ?, ?, ?)",
                        (store_id, channel, key.key_id, key.public_bytes()),
                    )
                candidate.chmod(0o600)
                os.link(candidate, store.path)
        except FileExistsError:
            raise ValueError("Node release store already exists") from None
        except (OSError, sqlite3.Error) as error:
            raise ValueError("Unable to initialize the Node release store") from error
        return store

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        if not stat.S_ISREG(self.path.lstat().st_mode):
            raise ValueError("Node release store must be a regular file")
        mode = "rw" if write else "ro"
        try:
            with closing(
                sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)
            ) as db:
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("PRAGMA foreign_keys = ON")
                if write:
                    db.execute("PRAGMA synchronous = EXTRA")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if (
                    db.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION_ID
                    or db.execute("PRAGMA user_version").fetchone()[0]
                    != _SCHEMA_VERSION
                ):
                    raise ValueError("Unrecognized Node release store format")
                yield db
        except (OSError, sqlite3.Error) as error:
            raise ValueError("Node release store I/O could not be confirmed") from error

    def _read(self, db: sqlite3.Connection) -> tuple[ReleaseState, KeyFile]:
        metadata = db.execute(
            "SELECT store_id, name, key_id, public_key FROM channel WHERE singleton = 1"
        ).fetchone()
        if metadata is None:
            raise ValueError("Node release channel metadata is missing")
        store_id, channel, signer, public_key = metadata
        if channel != self.channel:
            raise ValueError("Node release store does not match the selected channel")
        if (
            not isinstance(store_id, str)
            or _STORE_ID.fullmatch(store_id) is None
            or not isinstance(signer, str)
            or _KEY_ID.fullmatch(signer) is None
            or type(public_key) is not bytes
            or len(public_key) != 32
        ):
            raise ValueError("Invalid Node release channel metadata")
        key = KeyFile(signer, ROLE_ARTIFACT_SIGNER, public_key.hex())
        row = db.execute(
            "SELECT generation, sha256, restored_from FROM approvals "
            "ORDER BY generation DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return ReleaseState(channel, store_id, signer, 0, None, None), key
        generation, digest, restored = row
        if (
            type(generation) is not int
            or not 1 <= generation <= _MAX_GENERATION
            or not isinstance(digest, str)
            or _SHA256.fullmatch(digest) is None
            or restored is not None
            and (type(restored) is not int or not 1 <= restored < generation)
        ):
            raise ValueError("Invalid Node release approval record")
        return (
            ReleaseState(channel, store_id, signer, generation, digest, restored),
            key,
        )

    def status(self) -> ReleaseState:
        with self._db() as db:
            return self._read(db)[0]

    def _authenticate(
        self, artifact: Path, captured_code: bytes | None = None
    ) -> tuple[str, KeyFile, str]:
        if artifact.suffix != ".js":
            raise ValueError("Node release approval requires a compiled .js artifact")
        with self._db() as db:
            state, key = self._read(db)
        signature = verify_signature_with_key(
            artifact, key, captured_code=captured_code
        )
        return state.store_id, key, signature["sha256"]

    def verify(
        self, artifact: Path, *, captured_code: bytes | None = None
    ) -> ReleaseState:
        """Verify the exact delivered JS against one current approval snapshot."""
        store_id, key, digest = self._authenticate(artifact, captured_code)
        with self._db() as db:
            state, current_key = self._read(db)
            if state.store_id != store_id or current_key != key:
                raise ValueError("Node release channel changed during verification")
            if state.sha256 is None:
                raise ValueError("Node release channel has no active approval")
            if state.sha256 != digest:
                raise ValueError(
                    "Artifact is not the active Node release for this channel"
                )
            return state

    def approve(
        self,
        artifact: Path,
        *,
        previous: int,
        sha256: str,
        restore: int | None = None,
    ) -> ReleaseState:
        """Require the exact prior generation and record a forward approval."""
        if type(previous) is not int or not 0 <= previous < _MAX_GENERATION:
            raise ValueError("Invalid previous Node release generation")
        if not isinstance(sha256, str) or _SHA256.fullmatch(sha256) is None:
            raise ValueError("Approval requires the reviewed artifact SHA-256")
        if restore is not None and (
            type(restore) is not int or not 1 <= restore < previous
        ):
            raise ValueError(
                "Restore requires a generation earlier than the active one"
            )
        store_id, key, digest = self._authenticate(artifact)
        if digest != sha256:
            raise ValueError("Signed artifact differs from the reviewed SHA-256")
        with self._db(write=True) as db:
            state, current_key = self._read(db)
            if state.store_id != store_id or current_key != key:
                raise ValueError("Node release channel changed during approval")
            if state.generation != previous:
                raise ValueError(
                    "Node release approval has a stale previous generation"
                )
            if state.sha256 == digest:
                raise ValueError("Artifact is already the active Node release")
            if restore is None:
                if db.execute(
                    "SELECT 1 FROM approvals WHERE sha256 = ? LIMIT 1", (digest,)
                ).fetchone():
                    raise ValueError("Prior Node release requires explicit restoration")
            else:
                record = db.execute(
                    "SELECT sha256 FROM approvals WHERE generation = ?", (restore,)
                ).fetchone()
                if record is None or record[0] != digest:
                    raise ValueError(
                        "Restore artifact differs from the approved history"
                    )
            generation = previous + 1
            db.execute(
                "INSERT INTO approvals VALUES (?, ?, ?)",
                (generation, digest, restore),
            )
            db.commit()
            return ReleaseState(
                state.channel, state.store_id, state.signer, generation, digest, restore
            )

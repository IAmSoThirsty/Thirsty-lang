"""Trusted supervisor and durable one-use admission for signed stdout records."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import BinaryIO

from utf.tarl.authority import AuthorityVerifier, VerifiedAuthority
from utf.tarl.broker import BrokerDecision

MAX_RECORD_BYTES = 1024
_MAX_LINEAGE_DEPTH = 64
_MAX_REFUSALS = 2**63 - 1
_LEDGER_APPLICATION_ID = 0x54534C31  # SQLite file header: Thirsty shield ledger v1.


class ShieldDenied(Exception):
    """The supervisor refused an operation or cannot confirm its publication."""


def _grant_prefix(source: str, site: tuple[int, int]) -> str:
    if (
        type(source) is not str
        or type(site) is not tuple
        or len(site) != 2
        or any(type(n) is not int or n < 1 for n in site)
    ):
        raise ValueError("shield requires source text and a one-based line and column")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    digest = hashlib.sha256(normalized).hexdigest()
    return f"shield:v1:write:stdout:{digest}:{site[0]}:{site[1]}:"


def _record(text: str) -> bytes:
    if type(text) is not str or len(text) >= MAX_RECORD_BYTES:
        raise ValueError("shield requires a bounded UTF-8 stdout record")
    record = text.encode("utf-8") + b"\n"
    if len(record) > MAX_RECORD_BYTES:
        raise ValueError("shield stdout record exceeds the byte limit")
    return record


def stdout_grant(source: str, site: tuple[int, int], text: str) -> str:
    """Construct the scope for the issuer to sign, including the final LF."""
    return _grant_prefix(source, site) + hashlib.sha256(_record(text)).hexdigest()


def _state_directory(state_dir: str | Path | None) -> Path:
    if state_dir is None:
        state_dir = os.environ.get("THIRSTY_SHIELD_STATE_DIR")
    return (
        Path(state_dir)
        if state_dir is not None
        else Path.home() / ".thirsty-lang" / "shield"
    )


def _validate_run_id(run_id: str) -> None:
    if type(run_id) is not str or not re.fullmatch("[0-9a-f]{32}", run_id):
        raise ShieldDenied("shield run ID must be 32 lowercase hexadecimal digits")


@contextmanager
def _ledger_transaction(directory: Path) -> Iterator[sqlite3.Connection]:
    if not directory.is_absolute():
        raise ShieldDenied("shield state directory must be an absolute path")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "stdout.sqlite3")) as db, db:
        db.execute("PRAGMA synchronous = EXTRA")
        db.execute("BEGIN IMMEDIATE")
        file_id = db.execute("PRAGMA application_id").fetchone()[0]
        if file_id != _LEDGER_APPLICATION_ID:
            if file_id or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise ShieldDenied("unrecognized shield spend ledger")
            db.execute(
                "CREATE TABLE spent_stdout (spend_id BLOB PRIMARY KEY) WITHOUT ROWID"
            )
            db.execute(f"PRAGMA application_id = {_LEDGER_APPLICATION_ID}")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            db.execute(
                "CREATE TABLE stopped_runs (run_id TEXT PRIMARY KEY) WITHOUT ROWID"
            )
            db.execute("PRAGMA user_version = 1")
        elif version != 1:
            raise ShieldDenied("unsupported shield ledger schema")
        yield db


def stop_shield_run(run_id: str, *, state_dir: str | Path | None = None) -> None:
    """Durably close admission for a host-selected run, including future launches."""
    _validate_run_id(run_id)
    try:
        with _ledger_transaction(_state_directory(state_dir)) as db:
            db.execute(
                "INSERT INTO stopped_runs (run_id) VALUES (?) "
                "ON CONFLICT(run_id) DO NOTHING",
                (run_id,),
            )
    except (OSError, sqlite3.Error) as exc:
        raise ShieldDenied(
            "shield ledger unavailable; operator stop unconfirmed"
        ) from exc


@contextmanager
def _reserve_grant(
    directory: Path, spend_id: bytes, run_id: str | None = None
) -> Iterator[bool]:
    """Serialize the stop check and unique spend with the operator stop."""
    with _ledger_transaction(directory) as db:
        if (
            run_id is not None
            and db.execute(
                "SELECT 1 FROM stopped_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        ):
            raise ShieldDenied("shield run stopped by operator")
        cursor = db.execute(
            "INSERT INTO spent_stdout (spend_id) VALUES (?) "
            "ON CONFLICT(spend_id) DO NOTHING",
            (spend_id,),
        )
        yield cursor.rowcount == 1


@dataclass(slots=True)
class _Lineage:
    parent: _Lineage | None = None
    depth: int = 0
    surrendered: bool = False


@dataclass(frozen=True, slots=True)
class ShieldStatus:
    """Point-in-time supervisor observations shared by all handles."""

    outcome: str
    stopped: bool
    policy_refusals: int
    policy_refusal_limit: int | None


@dataclass(slots=True)
class _SharedRun:
    prefix: str
    authority: VerifiedAuthority | None
    sink: BinaryIO
    policy_refusal_limit: int | None
    state_dir: Path
    run_id: str | None
    policy_refusals: int = 0
    lock: Lock = field(default_factory=Lock)
    stopped: bool = False
    outcome: str = "unused"
    # A single adapter slot. Once it owns a record, admission can never reopen.
    admitted: bytes | None = None


class ShieldRun:
    """Host-owned handle with one shared stdout grant and an optional refusal limit."""

    __slots__ = ("_shared", "_lineage")

    def __init__(
        self,
        source: str,
        site: tuple[int, int],
        authority: VerifiedAuthority | None,
        sink: BinaryIO,
        *,
        policy_refusal_limit: int | None = None,
        state_dir: str | Path | None = None,
        run_id: str | None = None,
    ) -> None:
        if policy_refusal_limit is not None and (
            type(policy_refusal_limit) is not int
            or not 1 <= policy_refusal_limit <= _MAX_REFUSALS
        ):
            raise ValueError(
                "policy_refusal_limit must be a positive signed 64-bit integer"
            )
        if run_id is not None:
            _validate_run_id(run_id)
        self._shared = _SharedRun(
            _grant_prefix(source, site),
            authority if AuthorityVerifier.is_verified(authority) else None,
            sink,
            policy_refusal_limit,
            _state_directory(state_dir),
            run_id,
        )
        self._lineage = _Lineage()

    @property
    def authority(self) -> VerifiedAuthority | None:
        return self._shared.authority

    @property
    def outcome(self) -> str:
        """Shared adapter state: unused, in_flight, published, or unknown."""
        with self._shared.lock:
            return self._shared.outcome

    def snapshot(self) -> ShieldStatus:
        """Read counters and publication state together without evaluating policy."""
        state = self._shared
        with state.lock:
            return ShieldStatus(
                state.outcome,
                state.stopped,
                state.policy_refusals,
                state.policy_refusal_limit,
            )

    def matches(self, source: str, site: tuple[int, int]) -> bool:
        return self._shared.prefix == _grant_prefix(source, site)

    def derive(self) -> ShieldRun:
        if self._lineage.depth >= _MAX_LINEAGE_DEPTH:
            raise ShieldDenied("shield handle depth limit reached")
        return self._child(self._lineage.depth + 1)

    def _channel_handle(self) -> ShieldRun:
        """Attach one non-derivable transport leaf, even at maximum public depth."""
        if self._lineage.depth > _MAX_LINEAGE_DEPTH:
            raise ShieldDenied("shield channel handle cannot delegate")
        return self._child(_MAX_LINEAGE_DEPTH + 1)

    def _child(self, depth: int) -> ShieldRun:
        child = object.__new__(ShieldRun)
        child._shared = self._shared
        child._lineage = _Lineage(self._lineage, depth)
        return child

    def surrender(self) -> None:
        """Acknowledge revocation for this handle and its descendants."""
        with self._shared.lock:
            self._lineage.surrendered = True

    def stop(self) -> None:
        """Close admission across the run, including while the sink is busy."""
        with self._shared.lock:
            self._shared.stopped = True

    def _require_live(self, grant: str) -> None:
        """Called with the shared lock held."""
        state = self._shared
        if state.stopped:
            raise ShieldDenied("shield run stopped")
        lineage: _Lineage | None = self._lineage
        while lineage is not None:
            if lineage.surrendered:
                raise ShieldDenied("shield grant surrendered")
            lineage = lineage.parent
        if state.admitted is not None:
            raise ShieldDenied("shield stdout grant already spent")
        authority = state.authority
        if authority is None or authority.expires_at is None:
            raise ShieldDenied("shield requires a verified, expiring credential")
        if authority.authorization_error(None) is not None:
            raise ShieldDenied("shield credential is no longer valid")
        if not authority.has_grant(grant):
            raise ShieldDenied("shield credential has no grant for this stdout record")

    def _authorize(
        self, text: str, authorize: Callable[[], object], *, dispatch: bool
    ) -> bytes:
        try:
            record = _record(text)
        except ValueError as exc:
            raise ShieldDenied("invalid shield stdout record") from exc
        state = self._shared
        grant = state.prefix + hashlib.sha256(record).hexdigest()
        with state.lock:
            self._require_live(grant)
        # Proof evaluation can pause or reenter the supervisor. Stop and
        # surrender stay available, and the result cannot reserve a future use.
        try:
            decision = authorize()
            allowed = (
                decision is None
                or decision is True
                or (isinstance(decision, BrokerDecision) and decision.allowed)
            )
        except Exception as exc:
            self._record_policy_refusal(grant)
            raise ShieldDenied("stdout policy denied the shield operation") from exc
        if not allowed:
            self._record_policy_refusal(grant)
            raise ShieldDenied("stdout policy denied the shield operation")
        if dispatch:
            self._admit(grant, record)
        else:
            with state.lock:
                self._require_live(grant)
        return record

    def _admit(self, grant: str, record: bytes) -> None:
        state = self._shared
        authority = state.authority
        credential_digest = (
            authority.credential_digest if authority is not None else None
        )
        if credential_digest is None:
            raise ShieldDenied(
                "shield requires a verified credential for durable admission"
            )
        spend_id = hashlib.sha256(
            b"thirsty.shield.stdout.v1\0" + credential_digest + grant.encode("ascii")
        ).digest()
        handed_off = False
        try:
            # Wait for the database writer without holding the run or issuer lock.
            # A refused handoff rolls back the provisional debit.
            with _reserve_grant(state.state_dir, spend_id, state.run_id) as fresh:
                with state.lock:
                    self._require_live(grant)
                    if not fresh:
                        raise ShieldDenied("shield stdout grant already spent")
                    with AuthorityVerifier.admission_guard(authority) as error:
                        if error is not None:
                            raise ShieldDenied(f"shield credential denied: {error}")
                        state.admitted = record
                        state.outcome = "in_flight"
                        handed_off = True
            # Only a confirmed commit allows dispatch() to touch the sink.
        except (OSError, sqlite3.Error) as exc:
            if handed_off:
                with state.lock:
                    state.outcome = "unknown"
            raise ShieldDenied(
                "shield spend ledger unavailable; stdout denied"
            ) from exc

    def _record_policy_refusal(self, grant: str) -> None:
        state = self._shared
        with state.lock:
            # A late callback from a revoked or spent handle cannot stop its peers.
            self._require_live(grant)
            state.policy_refusals = min(state.policy_refusals + 1, _MAX_REFUSALS)
            if state.policy_refusals == state.policy_refusal_limit:
                state.stopped = True

    def check(self, text: str, authorize: Callable[[], object]) -> None:
        self._authorize(text, authorize, dispatch=False)

    def dispatch(self, text: str, authorize: Callable[[], object]) -> None:
        record = self._authorize(text, authorize, dispatch=True)
        state = self._shared
        outcome = "unknown"
        try:
            count = state.sink.write(record)
            if type(count) is not int or count != len(record):
                raise ShieldDenied("shield adapter did not confirm the full record")
            state.sink.flush()
            outcome = "published"
        except Exception as exc:
            raise ShieldDenied("shield stdout publication outcome unknown") from exc
        finally:
            with state.lock:
                state.outcome = outcome

    def close(self) -> None:
        self.surrender()

    def __enter__(self) -> ShieldRun:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

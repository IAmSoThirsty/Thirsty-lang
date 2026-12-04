"""Trusted supervisor and durable one-use admission for shield publications."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import InitVar, dataclass, field
from pathlib import Path
from secrets import token_bytes
from threading import Lock
from typing import BinaryIO
from uuid import uuid4

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.authority import AuthorityVerifier, VerifiedAuthority
from utf.tarl.broker import BrokerDecision
from utf.thirsty_lang import shield_files, shield_reports
from utf.thirsty_lang.shield_files import ShieldFile
from utf.thirsty_lang.shield_reports import (
    PendingReport,
    ReportQueueFull,
    ReportSelectors,
)
from utf.thirsty_lang.shield_reports import valid_selector_name as _valid_release_name

MAX_RECORD_BYTES = 1024
_MAX_LINEAGE_DEPTH = 64
_MAX_REFUSALS = 2**63 - 1
_LEDGER_APPLICATION_ID = 0x54534C31  # SQLite file header: Thirsty shield ledger v1.


class ShieldDenied(Exception):
    """The supervisor refused an operation or cannot confirm its publication."""


def _site_binding(source: str, site: tuple[int, int]) -> str:
    if (
        type(source) is not str
        or type(site) is not tuple
        or len(site) != 2
        or any(type(n) is not int or n < 1 for n in site)
    ):
        raise ValueError("shield requires source text and a one-based line and column")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    digest = hashlib.sha256(normalized).hexdigest()
    return f"{digest}:{site[0]}:{site[1]}:"


def _grant_prefix(
    source: str,
    site: tuple[int, int],
    run_id: str | None = None,
    generation: str | None = None,
) -> str:
    site_binding = _site_binding(source, site)
    if generation is not None:
        return f"shield:v2:write:stdout:{site_binding}{run_id}:{generation}:"
    return f"shield:v1:write:stdout:{site_binding}"


def _record(text: str) -> bytes:
    if type(text) is not str or len(text) >= MAX_RECORD_BYTES:
        raise ValueError("shield requires a bounded UTF-8 stdout record")
    record = text.encode("utf-8") + b"\n"
    if len(record) > MAX_RECORD_BYTES:
        raise ValueError("shield stdout record exceeds the byte limit")
    return record


def stdout_grant(
    source: str,
    site: tuple[int, int],
    text: str,
    *,
    run_id: str | None = None,
    generation: str | None = None,
) -> str:
    """Construct the signed scope for the record, including its final LF."""
    if run_id is not None and generation is None:
        raise ShieldDenied("a run-bound stdout grant requires a shield generation")
    _validate_run_binding(run_id, generation)
    prefix = _grant_prefix(source, site, run_id, generation)
    return prefix + hashlib.sha256(_record(text)).hexdigest()


@dataclass(frozen=True, slots=True)
class ShieldInput:
    """Supervisor-owned UTF-8 payload and private salt for its grant commitment."""

    text: InitVar[str]
    nonce: bytes = field(default_factory=lambda: token_bytes(32), repr=False)
    record: bytes = field(init=False, repr=False)

    def __post_init__(self, text: str) -> None:
        if type(self.nonce) is not bytes or len(self.nonce) != 32:
            raise ValueError("shield input nonce must be exactly 32 private bytes")
        object.__setattr__(self, "record", _record(text))


def release_target(recipient: str) -> str:
    """Return the exact TARL target for a named, supervisor-configured recipient."""
    if not _valid_release_name(recipient) or recipient == "stdout":
        raise ValueError("invalid shield release recipient")
    return f"shield-recipient:{recipient}"


def _release_scope(
    site: str,
    binding: str,
    recipient: str,
    value: ShieldInput,
    run_id: str,
    generation: str,
) -> str:
    if not _valid_release_name(binding) or type(value) is not ShieldInput:
        raise ValueError("invalid sealed shield input")
    release_target(recipient)
    digest = hashlib.sha256(
        b"thirsty.shield.input.v1\0" + value.nonce + value.record
    ).hexdigest()
    return (
        f"shield:v3:release:{site}{run_id}:{generation}:{binding}:{recipient}:{digest}"
    )


def release_grant(
    source: str,
    site: tuple[int, int],
    binding: str,
    recipient: str,
    value: ShieldInput,
    *,
    run_id: str,
    generation: str,
) -> str:
    """Bind a managed release to exact bytes, source, generation and recipient."""
    _validate_run_id(run_id)
    _validate_generation(generation)
    return _release_scope(
        _site_binding(source, site), binding, recipient, value, run_id, generation
    )


def _file_scope(
    site: str,
    binding: str,
    spec: ShieldFile,
    run_id: str,
    generation: str,
    recipient: str | None = None,
) -> str:
    if not _valid_release_name(binding) or type(spec) is not ShieldFile:
        raise ValueError("invalid sealed file binding")
    selection = f"read:{binding}"
    if recipient is not None:
        release_target(recipient)
        selection = f"release:{binding}:{recipient}"
    return f"shield:v5:file:{selection}:{site}{run_id}:{generation}:{spec.commitment()}"


def file_read_grant(
    source: str,
    site: tuple[int, int],
    binding: str,
    spec: ShieldFile,
    *,
    run_id: str,
    generation: str,
) -> str:
    """Bind one protected file capture to the source and managed generation."""
    _validate_run_id(run_id)
    _validate_generation(generation)
    return _file_scope(_site_binding(source, site), binding, spec, run_id, generation)


def file_release_grant(
    source: str,
    site: tuple[int, int],
    binding: str,
    recipient: str,
    spec: ShieldFile,
    *,
    run_id: str,
    generation: str,
) -> str:
    """Bind release of the independently captured file to an exact recipient."""
    _validate_run_id(run_id)
    _validate_generation(generation)
    release_target(recipient)
    return _file_scope(
        _site_binding(source, site), binding, spec, run_id, generation, recipient
    )


def _report_scope(
    site: str, selectors: ReportSelectors, run_id: str, generation: str
) -> str:
    digest = hashlib.sha256(selectors.wire_payload().encode("ascii")).hexdigest()
    return f"shield:v4:report:{site}{run_id}:{generation}:{digest}"


def report_grant(
    source: str,
    site: tuple[int, int],
    selectors: ReportSelectors,
    *,
    run_id: str,
    generation: str,
) -> str:
    """Bind a single peer report to exact selectors, source and generation."""
    _validate_run_id(run_id)
    _validate_generation(generation)
    if type(selectors) is not ReportSelectors:
        raise ValueError("invalid shield report selectors")
    return _report_scope(_site_binding(source, site), selectors, run_id, generation)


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


def _validate_generation(generation: str) -> None:
    if type(generation) is not str or not re.fullmatch("[0-9a-f]{32}", generation):
        raise ShieldDenied("shield generation must be 32 lowercase hexadecimal digits")


def _validate_run_binding(run_id: str | None, generation: str | None) -> None:
    if run_id is not None:
        _validate_run_id(run_id)
    if generation is not None:
        if run_id is None:
            raise ShieldDenied("a shield generation requires a shield run ID")
        _validate_generation(generation)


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
        if version in (0, 1):
            db.execute(
                "CREATE TABLE run_generations ("
                "run_id TEXT NOT NULL, generation TEXT NOT NULL, "
                "previous_generation TEXT, active INTEGER NOT NULL CHECK (active IN (0, 1)), "
                "PRIMARY KEY (run_id, generation)) WITHOUT ROWID"
            )
            db.execute(
                "CREATE UNIQUE INDEX active_run_generation "
                "ON run_generations(run_id) WHERE active = 1"
            )
        if version in (0, 1, 2):
            db.execute("ALTER TABLE run_generations ADD COLUMN audit_db TEXT")
            db.execute(
                "CREATE TABLE shield_admissions ("
                "sequence INTEGER PRIMARY KEY, intent_id TEXT NOT NULL UNIQUE, "
                "run_id TEXT NOT NULL, generation TEXT NOT NULL, "
                "scope_hash TEXT NOT NULL, "
                "admitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "outcome TEXT NOT NULL DEFAULT 'unknown' "
                "CHECK (outcome IN ('unknown', 'published')))"
            )
            db.execute(
                "CREATE INDEX shield_run_admissions ON shield_admissions(run_id, sequence)"
            )
            db.execute(
                "CREATE TABLE shield_audit_gaps ("
                "run_id TEXT PRIMARY KEY, generation TEXT NOT NULL, "
                "occurrences INTEGER NOT NULL, recorded_at TEXT NOT NULL "
                "DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID"
            )
            db.execute("PRAGMA user_version = 3")
        elif version != 3:
            raise ShieldDenied("unsupported shield ledger schema")
        yield db


def shield_inbox(
    supervisor: str, *, state_dir: str | Path | None = None, limit: int = 32
) -> list[dict[str, object]]:
    """Read the unacknowledged reports assigned to an operator's supervisor."""
    try:
        with _ledger_transaction(_state_directory(state_dir)) as db:
            return shield_reports.read_reports(db, supervisor, limit)
    except ValueError as exc:
        raise ShieldDenied(str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise ShieldDenied("shield review inbox unavailable") from exc


def acknowledge_shield_report(
    supervisor: str, report_id: str, *, state_dir: str | Path | None = None
) -> None:
    """Acknowledge a review item without altering the reported peer's authority."""
    try:
        with _ledger_transaction(_state_directory(state_dir)) as db:
            if not shield_reports.acknowledge(db, supervisor, report_id):
                raise ShieldDenied("shield report unavailable for this supervisor")
    except ValueError as exc:
        raise ShieldDenied(str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise ShieldDenied("shield report acknowledgement unconfirmed") from exc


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


def _require_unstopped(db: sqlite3.Connection, run_id: str) -> None:
    if db.execute("SELECT 1 FROM stopped_runs WHERE run_id = ?", (run_id,)).fetchone():
        raise ShieldDenied("shield run stopped by operator")


@dataclass(frozen=True, slots=True)
class _Generation:
    id: str
    previous: str | None
    audit_db: str | None


def _active_generation(db: sqlite3.Connection, run_id: str) -> _Generation | None:
    row = db.execute(
        "SELECT generation, previous_generation, audit_db FROM run_generations "
        "WHERE run_id = ? AND active = 1",
        (run_id,),
    ).fetchone()
    return _Generation(*row) if row is not None else None


def _required_archive(
    db: sqlite3.Connection, run_id: str, generation: str | None
) -> str | None:
    _require_unstopped(db, run_id)
    active = _active_generation(db, run_id)
    if (active.id if active is not None else None) != generation:
        raise ShieldDenied("shield run generation is no longer active")
    return active.audit_db if active is not None else None


def _sqlite_files(path: Path) -> tuple[set[Path], set[tuple[int, int]]]:
    paths = {
        base.with_name(base.name + suffix).resolve()
        for base in {path, path.resolve()}
        for suffix in ("", "-journal", "-wal", "-shm")
    }
    identities = set()
    for file in paths:
        try:
            stat = file.stat()
        except FileNotFoundError:
            continue
        identities.add((stat.st_dev, stat.st_ino))
    return paths, identities


def _audit_path(path: str | Path, directory: Path) -> str:
    archive = Path(path).resolve()
    archive_paths, archive_ids = _sqlite_files(archive)
    ledger_paths, ledger_ids = _sqlite_files(directory / "stdout.sqlite3")
    if archive_paths & ledger_paths or archive_ids & ledger_ids:
        raise ShieldDenied(
            "shield audit archive must be separate from the shield ledger"
        )
    return str(archive)


def renew_shield_run(
    run_id: str,
    generation: str,
    *,
    previous: str | None = None,
    state_dir: str | Path | None = None,
    audit_db: str | Path | None = None,
) -> None:
    """Register or replace the active generation for a trusted operator."""
    _validate_run_id(run_id)
    _validate_generation(generation)
    if previous is not None:
        _validate_generation(previous)
    if generation == previous:
        raise ShieldDenied("renewal requires a distinct shield generation")

    directory = _state_directory(state_dir)
    try:
        archive = _audit_path(audit_db, directory) if audit_db is not None else None
    except (OSError, RuntimeError, ValueError) as exc:
        raise ShieldDenied("invalid shield audit archive path") from exc

    try:
        with _ledger_transaction(directory) as db:
            _require_unstopped(db, run_id)
            active = _active_generation(db, run_id)
            if archive is None and active is not None:
                archive = active.audit_db
            if active == _Generation(generation, previous, archive):
                return
            current = active.id if active is not None else None
            if previous != current:
                raise ShieldDenied(
                    "shield renewal does not match the active generation"
                )
            db.execute(
                "UPDATE run_generations SET active = 0 WHERE run_id = ? AND active = 1",
                (run_id,),
            )
            cursor = db.execute(
                "INSERT INTO run_generations "
                "(run_id, generation, previous_generation, active, audit_db) "
                "VALUES (?, ?, ?, 1, ?) ON CONFLICT(run_id, generation) DO NOTHING",
                (run_id, generation, previous, archive),
            )
            if cursor.rowcount != 1:
                raise ShieldDenied("a retired shield generation cannot be reactivated")
    except (OSError, sqlite3.Error) as exc:
        raise ShieldDenied(
            "shield ledger unavailable; generation renewal unconfirmed"
        ) from exc


@dataclass(frozen=True, slots=True)
class _AuditIntent:
    archive: str
    id: str
    scope_hash: str


def _persist_audit_intent(
    directory: Path, run_id: str, generation: str, intent: _AuditIntent, kind: str
) -> None:
    try:
        with TarlAuditArchive(_audit_path(intent.archive, directory)) as archive:
            archive.store_shield_intent(
                intent.id, run_id, generation, intent.scope_hash
            )
    except (ShieldDenied, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        try:
            with _ledger_transaction(directory) as db:
                db.execute(
                    "INSERT INTO shield_audit_gaps (run_id, generation, occurrences) "
                    "VALUES (?, ?, 1) ON CONFLICT(run_id) DO UPDATE SET "
                    "generation = excluded.generation, recorded_at = CURRENT_TIMESTAMP, "
                    "occurrences = occurrences + (occurrences < ?)",
                    (run_id, generation, _MAX_REFUSALS),
                )
        except (ShieldDenied, OSError, sqlite3.Error):
            raise ShieldDenied(
                "required shield audit unavailable; gap unconfirmed"
            ) from exc
        raise ShieldDenied(f"required shield audit unavailable; {kind} denied") from exc


def shield_audit_report(
    run_id: str, *, state_dir: str | Path | None = None
) -> dict[str, object]:
    """Read operator observations from the ledger without opening the archive."""
    _validate_run_id(run_id)
    try:
        with _ledger_transaction(_state_directory(state_dir)) as db:
            db.row_factory = sqlite3.Row
            active = _active_generation(db, run_id)
            stopped = db.execute(
                "SELECT 1 FROM stopped_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            admission = db.execute(
                "SELECT intent_id, generation, scope_hash, admitted_at, outcome "
                "FROM shield_admissions WHERE run_id = ? ORDER BY sequence DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            unconfirmed = db.execute(
                "SELECT COUNT(*) FROM shield_admissions WHERE run_id = ? AND outcome = 'unknown'",
                (run_id,),
            ).fetchone()[0]
            captured, unconfirmed_reads = shield_files.capture_summary(db, run_id)
            gap = db.execute(
                "SELECT generation, occurrences, recorded_at, "
                "'required_archive_unavailable' AS reason FROM shield_audit_gaps WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            return {
                "run_id": run_id,
                "active_generation": active.id if active is not None else None,
                "audit_required": active is not None and active.audit_db is not None,
                "unconfirmed_dispatches": unconfirmed,
                "last_audited_file_read": captured,
                "unconfirmed_file_reads": unconfirmed_reads,
                "stopped": stopped is not None,
                "last_audited_dispatch": (
                    dict(admission) if admission is not None else None
                ),
                "audit_gap": dict(gap) if gap is not None else None,
            }
    except (OSError, sqlite3.Error) as exc:
        raise ShieldDenied(
            "shield ledger unavailable; audit report unconfirmed"
        ) from exc


@contextmanager
def _reserve_grant(
    directory: Path,
    spend_id: bytes,
    run_id: str | None = None,
    generation: str | None = None,
    audit: _AuditIntent | None = None,
    *,
    report: PendingReport | None = None,
    file_read: bool = False,
) -> Iterator[bool]:
    """Order stop, generation, audit, and the durable spend at final admission."""
    with _ledger_transaction(directory) as db:
        required = (
            _required_archive(db, run_id, generation) if run_id is not None else None
        )
        if required != (audit.archive if audit is not None else None):
            raise ShieldDenied("shield has no confirmed required audit intent")
        cursor = db.execute(
            "INSERT INTO spent_stdout (spend_id) VALUES (?) "
            "ON CONFLICT(spend_id) DO NOTHING",
            (spend_id,),
        )
        fresh = cursor.rowcount == 1
        if fresh:
            if report is not None:
                shield_reports.enqueue(
                    db, report, audit.id if audit is not None else None
                )
            if audit is not None and file_read:
                assert run_id is not None and generation is not None
                shield_files.record_admission(
                    db, audit.id, run_id, generation, audit.scope_hash
                )
            elif audit is not None:
                db.execute(
                    "INSERT INTO shield_admissions (intent_id, run_id, generation, scope_hash, outcome) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        audit.id,
                        run_id,
                        generation,
                        audit.scope_hash,
                        "published" if report else "unknown",
                    ),
                )
        yield fresh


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
    file_outcome: str = "unused"


@dataclass(slots=True)
class _SharedRun:
    prefix: str
    site: str
    authority: VerifiedAuthority | None
    sink: BinaryIO
    policy_refusal_limit: int | None
    state_dir: Path
    run_id: str | None
    generation: str | None
    inputs: dict[str, ShieldInput]
    recipients: dict[str, BinaryIO]
    report_supervisor: str | None
    files: dict[str, ShieldFile]
    policy_refusals: int = 0
    lock: Lock = field(default_factory=Lock)
    stopped: bool = False
    outcome: str = "unused"
    # A single adapter slot. Once it owns a record, admission can never reopen.
    admitted: bool = False
    audit_intent_id: str | None = None
    file_outcome: str = "unused"
    file_intent_id: str | None = None
    captured_file: tuple[str, bytes] | None = None


class ShieldRun:
    """Host-owned handle with one shared publication slot and optional refusal limit."""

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
        generation: str | None = None,
        inputs: Mapping[str, ShieldInput] | None = None,
        recipients: Mapping[str, BinaryIO] | None = None,
        report_supervisor: str | None = None,
        files: Mapping[str, ShieldFile] | None = None,
    ) -> None:
        if policy_refusal_limit is not None and (
            type(policy_refusal_limit) is not int
            or not 1 <= policy_refusal_limit <= _MAX_REFUSALS
        ):
            raise ValueError(
                "policy_refusal_limit must be a positive signed 64-bit integer"
            )
        _validate_run_binding(run_id, generation)
        if (inputs or recipients or files) and generation is None:
            raise ValueError("sealed inputs require a managed shield generation")
        if files is not None and len(files) > 64:
            raise ValueError("shield file binding limit exceeded")
        if report_supervisor is not None and (
            not _valid_release_name(report_supervisor) or generation is None
        ):
            raise ValueError(
                "report supervisor requires a valid name and managed generation"
            )
        if (inputs is not None and len(inputs) > 64) or (
            recipients is not None and len(recipients) > 64
        ):
            raise ValueError("shield input or recipient limit exceeded")
        protected = dict(inputs) if inputs is not None else {}
        routes = dict(recipients) if recipients is not None else {}
        sources = dict(files) if files is not None else {}
        for name, spec in sources.items():
            if (
                not _valid_release_name(name)
                or type(spec) is not ShieldFile
                or name in protected
            ):
                raise ValueError("invalid sealed shield file binding")
        for name, value in protected.items():
            if not _valid_release_name(name) or type(value) is not ShieldInput:
                raise ValueError("invalid sealed shield input")
        for name, endpoint in routes.items():
            release_target(name)
            if (
                endpoint is sink
                or not callable(getattr(endpoint, "write", None))
                or not callable(getattr(endpoint, "flush", None))
            ):
                raise ValueError("shield recipient requires a separate binary sink")
        site_binding = _site_binding(source, site)
        self._shared = _SharedRun(
            _grant_prefix(source, site, run_id, generation),
            site_binding,
            authority if AuthorityVerifier.is_verified(authority) else None,
            sink,
            policy_refusal_limit,
            _state_directory(state_dir),
            run_id,
            generation,
            protected,
            routes,
            report_supervisor,
            sources,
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
                state.file_outcome,
            )

    def matches(self, source: str, site: tuple[int, int]) -> bool:
        state = self._shared
        return state.prefix == _grant_prefix(
            source, site, state.run_id, state.generation
        )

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

    def _require_live(self, grant: str, kind: str) -> None:
        """Called with the shared lock held."""
        state = self._shared
        if state.stopped:
            raise ShieldDenied("shield run stopped")
        lineage: _Lineage | None = self._lineage
        while lineage is not None:
            if lineage.surrendered:
                raise ShieldDenied("shield grant surrendered")
            lineage = lineage.parent
        if state.admitted:
            raise ShieldDenied(f"shield {kind} grant already spent")
        if kind == "file-read" and state.file_outcome != "unused":
            raise ShieldDenied("shield file read slot already spent")
        if state.file_outcome == "in_flight":
            raise ShieldDenied("shield file capture is in progress")
        authority = state.authority
        if authority is None or authority.expires_at is None:
            raise ShieldDenied("shield requires a verified, expiring credential")
        if authority.authorization_error(None) is not None:
            raise ShieldDenied("shield credential is no longer valid")
        if not authority.has_grant(grant):
            raise ShieldDenied(f"shield credential has no grant for this {kind} record")

    def _authorize(
        self,
        grant: str,
        authorize: Callable[[], object],
        *,
        dispatch: bool,
        kind: str,
        report: PendingReport | None = None,
    ) -> None:
        state = self._shared
        with state.lock:
            self._require_live(grant, kind)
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
            self._record_policy_refusal(grant, kind)
            raise ShieldDenied(f"{kind} policy denied the shield operation") from exc
        if not allowed:
            self._record_policy_refusal(grant, kind)
            raise ShieldDenied(f"{kind} policy denied the shield operation")
        if dispatch:
            self._admit(grant, kind, report=report)
        else:
            with state.lock:
                self._require_live(grant, kind)

    def _admit(self, grant: str, kind: str, *, report: PendingReport | None) -> None:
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
            f"thirsty.shield.{kind}.v1\0".encode("ascii")
            + credential_digest
            + grant.encode("ascii")
        ).digest()
        handed_off = False
        audit = None
        file_read = kind == "file-read"
        try:
            if state.run_id is not None and state.generation is not None:
                with _ledger_transaction(state.state_dir) as db:
                    archive = _required_archive(db, state.run_id, state.generation)
                    if (
                        archive is not None
                        and db.execute(
                            "SELECT 1 FROM spent_stdout WHERE spend_id = ?", (spend_id,)
                        ).fetchone()
                    ):
                        raise ShieldDenied(f"shield {kind} grant already spent")
                    if report is not None:
                        shield_reports.check_capacity(db, report)
                if archive is not None:
                    # Keep the run, issuer and ledger unlocked during archive I/O.
                    audit = _AuditIntent(
                        archive,
                        uuid4().hex,
                        hashlib.sha256(grant.encode("ascii")).hexdigest(),
                    )
                    _persist_audit_intent(
                        state.state_dir, state.run_id, state.generation, audit, kind
                    )

            # A refused handoff rolls back the provisional debit and ledger entry.
            arguments = (
                state.state_dir,
                spend_id,
                state.run_id,
                state.generation,
                audit,
            )
            if file_read:
                reservation = _reserve_grant(*arguments, file_read=True)
            elif report is not None:
                reservation = _reserve_grant(*arguments, report=report)
            else:
                reservation = _reserve_grant(*arguments)
            with reservation as fresh:
                with state.lock:
                    self._require_live(grant, kind)
                    if not fresh:
                        raise ShieldDenied(f"shield {kind} grant already spent")
                    with AuthorityVerifier.admission_guard(authority) as error:
                        if error is not None:
                            raise ShieldDenied(f"shield credential denied: {error}")
                        if file_read:
                            state.file_outcome = "in_flight"
                            state.file_intent_id = (
                                audit.id if audit is not None else None
                            )
                        else:
                            state.admitted = True
                            state.audit_intent_id = (
                                audit.id if audit is not None else None
                            )
                            state.outcome = "in_flight"
                        handed_off = True
            # Only a confirmed commit can expose the sink or a queued report.
            if report is not None:
                with state.lock:
                    state.outcome = "published"
        except ReportQueueFull as exc:
            raise ShieldDenied(str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            if handed_off:
                with state.lock:
                    if file_read:
                        state.file_outcome = "unknown"
                    else:
                        state.outcome = "unknown"
            raise ShieldDenied(
                f"shield spend ledger unavailable; {kind} denied"
            ) from exc

    def _record_policy_refusal(self, grant: str, kind: str) -> None:
        state = self._shared
        with state.lock:
            # A late callback from a revoked or spent handle cannot stop its peers.
            self._require_live(grant, kind)
            state.policy_refusals = min(state.policy_refusals + 1, _MAX_REFUSALS)
            if state.policy_refusals == state.policy_refusal_limit:
                state.stopped = True

    def _stdout_request(self, text: str) -> tuple[str, bytes]:
        try:
            record = _record(text)
        except ValueError as exc:
            raise ShieldDenied("invalid shield stdout record") from exc
        return self._shared.prefix + hashlib.sha256(record).hexdigest(), record

    def check(self, text: str, authorize: Callable[[], object]) -> None:
        grant, _ = self._stdout_request(text)
        self._authorize(grant, authorize, dispatch=False, kind="stdout")

    def dispatch(self, text: str, authorize: Callable[[], object]) -> None:
        grant, record = self._stdout_request(text)
        self._authorize(grant, authorize, dispatch=True, kind="stdout")
        self._publish(record, self._shared.sink, "stdout")

    def release(
        self, binding: str, recipient: str, authorize: Callable[[str], object]
    ) -> None:
        """Release the protected bytes through the one-use dispatch boundary."""
        state = self._shared
        try:
            target = release_target(recipient)
            if not _valid_release_name(binding):
                raise ValueError("invalid sealed input name")
            if state.run_id is None or state.generation is None:
                raise ValueError("release requires a managed generation")
            payload = state.inputs[binding]
            endpoint = state.recipients[recipient]
        except (KeyError, ValueError):
            raise ShieldDenied(
                "shield release binding or recipient unavailable"
            ) from None
        grant = _release_scope(
            state.site, binding, recipient, payload, state.run_id, state.generation
        )
        self._authorize(grant, lambda: authorize(target), dispatch=True, kind="release")
        self._publish(payload.record, endpoint, "release")

    def _configured_file(self, binding: str) -> tuple[ShieldFile, str, str]:
        state = self._shared
        if (
            not _valid_release_name(binding)
            or state.run_id is None
            or state.generation is None
        ):
            raise ShieldDenied("shield file binding unavailable")
        spec = state.files.get(binding)
        if spec is None:
            raise ShieldDenied("shield file binding unavailable")
        return spec, state.run_id, state.generation

    def capture_file(
        self, binding: str, authorize: Callable[[str, str], object]
    ) -> None:
        """Admit one bounded, read-only capture and keep its bytes in the supervisor."""
        state = self._shared
        spec, run_id, generation = self._configured_file(binding)
        grant = _file_scope(state.site, binding, spec, run_id, generation)
        self._authorize(
            grant,
            lambda: authorize(spec.read_target, spec.canonical_path),
            dispatch=True,
            kind="file-read",
        )
        outcome = "unknown"
        data = None
        try:
            data = shield_files.capture(spec)
            outcome = "captured"
        except (OSError, ValueError):
            outcome = "withheld"
            raise ShieldDenied("shield file capture withheld") from None
        finally:
            with state.lock:
                if data is not None:
                    state.captured_file = (binding, data)
                state.file_outcome = outcome
            if state.file_intent_id is not None and outcome != "unknown":
                try:
                    with _ledger_transaction(state.state_dir) as db:
                        shield_files.confirm_capture(db, state.file_intent_id, outcome)
                except (ShieldDenied, OSError, sqlite3.Error):
                    # The durable result stays unknown if confirmation cannot commit.
                    pass

    def release_file(
        self, binding: str, recipient: str, authorize: Callable[[str], object]
    ) -> None:
        """Release only the exact bytes captured by this live supervisor."""
        state = self._shared
        spec, run_id, generation = self._configured_file(binding)
        try:
            target = release_target(recipient)
            endpoint = state.recipients[recipient]
        except (KeyError, ValueError):
            raise ShieldDenied("shield file release recipient unavailable") from None
        with state.lock:
            snapshot = state.captured_file
        if snapshot is None or snapshot[0] != binding:
            raise ShieldDenied("shield file has no verified capture")
        grant = _file_scope(state.site, binding, spec, run_id, generation, recipient)
        self._authorize(grant, lambda: authorize(target), dispatch=True, kind="release")
        self._publish(snapshot[1], endpoint, "release")

    def report(
        self, selectors: ReportSelectors, authorize: Callable[[str], object]
    ) -> None:
        """Submit a one-use review item. Never apply a containment action to its peer."""
        state = self._shared
        if type(selectors) is not ReportSelectors or (
            selectors.supervisor != state.report_supervisor
            or state.run_id is None
            or state.generation is None
        ):
            raise ShieldDenied("shield report supervisor unavailable")
        authority = state.authority
        if authority is None:
            raise ShieldDenied("shield report requires a verified credential")
        try:
            report = PendingReport(
                selectors,
                authority.key_id,
                authority.subject,
                state.run_id,
                state.generation,
            )
        except ValueError as exc:
            raise ShieldDenied("invalid shield reporter identity") from exc
        grant = _report_scope(state.site, selectors, state.run_id, state.generation)
        self._authorize(
            grant,
            lambda: authorize(selectors.target),
            dispatch=True,
            kind="report",
            report=report,
        )

    def _publish(self, record: bytes, sink: BinaryIO, kind: str) -> None:
        state = self._shared
        outcome = "unknown"
        try:
            count = sink.write(record)
            if type(count) is not int or count != len(record):
                raise ShieldDenied("shield adapter did not confirm the full record")
            sink.flush()
            outcome = "published"
        except Exception as exc:
            if kind == "release":
                raise ShieldDenied(
                    "shield release publication outcome unknown"
                ) from None
            raise ShieldDenied("shield stdout publication outcome unknown") from exc
        finally:
            with state.lock:
                state.outcome = outcome
        if state.audit_intent_id is not None:
            try:
                with _ledger_transaction(state.state_dir) as db:
                    db.execute(
                        "UPDATE shield_admissions SET outcome = 'published' WHERE intent_id = ?",
                        (state.audit_intent_id,),
                    )
            except (ShieldDenied, OSError, sqlite3.Error):
                # The sink confirmed publication. Its durable outcome can remain
                # unknown when the ledger cannot accept the confirmation.
                pass

    def close(self) -> None:
        self.surrender()

    def __enter__(self) -> ShieldRun:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

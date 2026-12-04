"""
T.A.R.L. Temporal Audit Archive — Phase 5

Append-only, thread-safe SQLite store for TarlProof certificates.
Supports querying by verdict and time window.

Usage::

    with TarlAuditArchive("tarl_audit.db") as arc:
        arc.store(proof, expires_at=decision.expires_at)
        for p in arc.query(verdict="DENY", from_dt="2026-01-01"):
            print(p.to_json())
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from re import fullmatch

from utf.tarl.spec import TarlProof, TarlVerdict

# Genesis link for the per-archive hash chain (prev_hash of the first record).
_GENESIS = "sha256:" + hashlib.sha256(b"TARL-AUDIT-GENESIS").hexdigest()


def _entry_hash(prev_hash: str, proof_json: str) -> str:
    """Chain link: binds this record to its predecessor and its exact contents."""
    h = hashlib.sha256()
    h.update(prev_hash.encode("utf-8"))
    h.update(b"\x00")
    h.update(proof_json.encode("utf-8"))
    return "sha256:" + h.hexdigest()


@dataclass
class ChainVerification:
    """Result of walking the archive's hash chain end to end."""

    valid: bool
    length: int
    broken_at: int | None = None  # row id where the chain first breaks
    reason: str = ""

    def __str__(self) -> str:
        status = "INTACT" if self.valid else "BROKEN"
        tail = "" if self.valid else f" at row {self.broken_at}: {self.reason}"
        return f"[{status}] audit chain, {self.length} record(s){tail}"


@dataclass(frozen=True)
class _Journal:
    table: str
    schema: str
    label: str
    success: str
    genesis: str
    has_destination: bool = False

    @property
    def outcomes(self) -> tuple[str, str, str]:
        return self.success, "uncertain", "not_dispatched"

    @property
    def destination_column(self) -> str:
        return ", destination_integrity" if self.has_destination else ""


_STDOUT = _Journal(
    "stdout_events",
    "thirsty.stdout.v1",
    "stdout",
    "flushed",
    "sha256:" + hashlib.sha256(b"TARL-STDOUT-GENESIS-v1").hexdigest(),
)
_FILE_PUBLICATION = _Journal(
    "file_publication_events",
    "thirsty.file-publication.v1",
    "file publication",
    "published",
    "sha256:" + hashlib.sha256(b"TARL-FILE-PUBLICATION-GENESIS-v1").hexdigest(),
    has_destination=True,
)


@dataclass(frozen=True)
class PublicationReceipt:
    dispatch_id: str
    run_id: str
    proof_id: int
    proof_hash: str
    prepared_at: str
    outcome: str = "unresolved"
    observed_at: str | None = None


@dataclass(frozen=True, kw_only=True)
class FilePublicationReceipt(PublicationReceipt):
    destination_integrity: str


@dataclass(frozen=True)
class PublicationReport:
    valid: bool
    head: str
    receipts: tuple[PublicationReceipt, ...] = ()
    error: str = ""


StdoutReceipt = PublicationReceipt
StdoutReport = PublicationReport


def _journal_schema(journal: _Journal) -> str:
    destination = (
        "destination_integrity TEXT NOT NULL," if journal.has_destination else ""
    )
    return f"""
        CREATE TABLE IF NOT EXISTS {journal.table} (
            id INTEGER PRIMARY KEY,
            dispatch_id TEXT NOT NULL,
            phase TEXT NOT NULL CHECK(phase IN ('intent', 'outcome')),
            outcome TEXT NOT NULL CHECK(
                (phase = 'intent' AND outcome = 'unresolved') OR
                (phase = 'outcome' AND outcome IN ('{journal.success}', 'uncertain', 'not_dispatched'))
            ),
            recorded_at TEXT NOT NULL,
            run_id TEXT NOT NULL,
            proof_id INTEGER NOT NULL,
            proof_hash TEXT NOT NULL,
            {destination}
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL,
            UNIQUE(dispatch_id, phase)
        );
    """


def _effect_record(
    journal: _Journal,
    dispatch_id: str,
    phase: str,
    outcome: str,
    recorded_at: str,
    run_id: str,
    proof_id: int,
    proof_hash: str,
    destination_integrity: str | None,
) -> str:
    fields = [
        journal.schema,
        dispatch_id,
        phase,
        outcome,
        recorded_at,
        run_id,
        proof_id,
        proof_hash,
    ]
    if journal.has_destination:
        fields.append(destination_integrity)
    return json.dumps(fields, separators=(",", ":"))


class TarlAuditArchive:
    """
    Append-only audit log of TarlProof certificates backed by SQLite.

    Thread-safe: concurrent stores and queries are serialised by an
    internal lock.  Use the context-manager form to ensure the connection
    is closed properly::

        with TarlAuditArchive("tarl_audit.db") as archive:
            archive.store(proof)

    Or manage the lifecycle manually with :meth:`close`.

    ``lock_timeout_seconds`` controls the SQLite connection's wait for a database
    lock. It defaults to 5 seconds and accepts finite built-in ``int`` or ``float``
    values from 0 to 300 inclusive; booleans are not accepted. This is a SQLite
    lock wait, not a deadline for an entire archive operation.
    """

    def __init__(
        self,
        db_path: str = "tarl_audit.db",
        *,
        lock_timeout_seconds: float = 5.0,
        create: bool = True,
        read_only: bool = False,
    ) -> None:
        """Initialize an archive or reopen an existing one without migrating it."""
        if type(lock_timeout_seconds) not in (int, float):
            raise TypeError("lock_timeout_seconds must be a built-in int or float")
        # Check the range before converting to float so huge integers are rejected
        # consistently without an OverflowError. NaN and infinities also fail.
        if not 0 <= lock_timeout_seconds <= 300:
            raise ValueError(
                "lock_timeout_seconds must be finite and between 0 and 300"
            )
        if read_only and create:
            raise ValueError("A read-only archive requires create=False")
        self._lock_timeout_seconds = float(lock_timeout_seconds)
        self._path = db_path
        self._create = create
        self._read_only = read_only
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        try:
            if create:
                self._ensure_schema()
            else:
                self._connect()
        except (OSError, sqlite3.Error):
            self.close()
            raise

    # ── Schema ────────────────────────────────────────────────────────────────

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            path = (
                self._path
                if self._create
                else Path(self._path).absolute().as_uri()
                + ("?mode=ro" if self._read_only else "?mode=rw")
            )
            self._conn = sqlite3.connect(
                path,
                timeout=self._lock_timeout_seconds,
                check_same_thread=False,
                uri=not self._create,
            )
        return self._conn

    def _ensure_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS proofs (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    policy_hash   TEXT    NOT NULL,
                    context_hash  TEXT    NOT NULL,
                    verdict       TEXT    NOT NULL,
                    rule_index    INTEGER NOT NULL,
                    evaluated_at  TEXT    NOT NULL,
                    expires_at    TEXT,
                    signature     TEXT,
                    proof_json    TEXT    NOT NULL,
                    prev_hash     TEXT,
                    entry_hash    TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_verdict
                    ON proofs (verdict);
                CREATE INDEX IF NOT EXISTS idx_evaluated_at
                    ON proofs (evaluated_at);
            """)
            conn.executescript(
                _journal_schema(_STDOUT) + _journal_schema(_FILE_PUBLICATION)
            )
            # Migrate older archives that predate the hash chain.
            existing = {
                r[1] for r in conn.execute("PRAGMA table_info(proofs)").fetchall()
            }
            for col in ("prev_hash", "entry_hash"):
                if col not in existing:
                    conn.execute(f"ALTER TABLE proofs ADD COLUMN {col} TEXT")
            conn.commit()

    # ── Write ─────────────────────────────────────────────────────────────────

    def store(
        self,
        proof: TarlProof,
        expires_at: str | None = None,
    ) -> int:
        """
        Persist a proof in the archive.

        :param proof:       The TarlProof to store.
        :param expires_at:  Optional ISO-8601 UTC expiry from TarlDecision.expires_at.
        :returns:           Row id of the inserted record.
        """
        proof_json = proof.to_json()
        with self._lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Hold the SQLite writer reservation while reading and extending the head.
                head = conn.execute(
                    "SELECT entry_hash FROM proofs ORDER BY id DESC LIMIT 1"
                ).fetchone()
                prev_hash = head[0] if head and head[0] else _GENESIS
                entry_hash = _entry_hash(prev_hash, proof_json)
                cursor = conn.execute(
                    """INSERT INTO proofs
                       (policy_hash, context_hash, verdict, rule_index,
                        evaluated_at, expires_at, signature, proof_json,
                        prev_hash, entry_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        proof.policy_hash,
                        proof.context_hash,
                        proof.verdict.value,
                        proof.rule_index,
                        proof.evaluated_at,
                        expires_at,
                        proof.signature or None,
                        proof_json,
                        prev_hash,
                        entry_hash,
                    ),
                )
                conn.commit()
                # lastrowid is the new AUTOINCREMENT id after a successful INSERT;
                # it is only None if no row was inserted (never on this path).
                return cursor.lastrowid or 0
            except BaseException:
                conn.rollback()
                raise

    def store_shield_intent(
        self, intent_id: str, run_id: str, generation: str, scope_hash: str
    ) -> None:
        """Commit a redacted intent independently of the TARL proof chain."""
        with self._lock:
            conn = self._connect()
            conn.execute("PRAGMA synchronous = EXTRA")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS shield_dispatch_intents ("
                    "intent_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, "
                    "generation TEXT NOT NULL, scope_hash TEXT NOT NULL, "
                    "recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP) WITHOUT ROWID"
                )
                conn.execute(
                    "INSERT INTO shield_dispatch_intents "
                    "(intent_id, run_id, generation, scope_hash) VALUES (?, ?, ?, ?)",
                    (intent_id, run_id, generation, scope_hash),
                )

    # ── Publication observations ─────────────────────────────────────────────

    def protects_destination(self, destination: str) -> bool:
        """Recognize the active archive and its SQLite companions."""
        with self._lock:
            databases = self._connect().execute("PRAGMA database_list").fetchall()
        filename = next((row[2] for row in databases if row[1] == "main"), "")
        if not filename:
            return False
        target = Path(destination).resolve()
        storage = Path(filename)
        for path in {storage, storage.resolve()}:
            if any(
                target == Path(str(path) + suffix).resolve()
                for suffix in ("", "-journal", "-wal", "-shm")
            ):
                return True
        return False

    @staticmethod
    def _append_effect_event(
        conn: sqlite3.Connection,
        journal: _Journal,
        dispatch_id: str,
        phase: str,
        outcome: str,
        run_id: str,
        proof_id: int,
        proof_hash: str,
        destination_integrity: str | None = None,
    ) -> None:
        recorded_at = datetime.now(UTC).isoformat()
        record = _effect_record(
            journal,
            dispatch_id,
            phase,
            outcome,
            recorded_at,
            run_id,
            proof_id,
            proof_hash,
            destination_integrity,
        )
        latest = conn.execute(
            f"SELECT entry_hash FROM {journal.table} ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev = latest[0] if latest else journal.genesis
        destination_value = ", ?" if journal.has_destination else ""
        destination_arg = (destination_integrity,) if journal.has_destination else ()
        conn.execute(
            f"""INSERT INTO {journal.table}
                (dispatch_id, phase, outcome, recorded_at, run_id, proof_id, proof_hash
                 {journal.destination_column}, prev_hash, entry_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?{destination_value}, ?, ?)""",
            (
                dispatch_id,
                phase,
                outcome,
                recorded_at,
                run_id,
                proof_id,
                proof_hash,
                *destination_arg,
                prev,
                _entry_hash(prev, record),
            ),
        )

    def prepare_stdout(self, proof: TarlProof, dispatch_id: str) -> None:
        """Commit a stdout intent anchored to a persisted launch decision."""
        self._prepare_effect(_STDOUT, proof, dispatch_id)

    def prepare_file_publication(
        self, proof: TarlProof, dispatch_id: str, destination_integrity: str
    ) -> None:
        """Commit the destination digest and authorization before publication."""
        if not fullmatch("sha256-[0-9a-f]{64}", destination_integrity):
            raise ValueError("Invalid file publication destination digest")
        self._prepare_effect(
            _FILE_PUBLICATION, proof, dispatch_id, destination_integrity
        )

    def _prepare_effect(
        self,
        journal: _Journal,
        proof: TarlProof,
        dispatch_id: str,
        destination_integrity: str | None = None,
    ) -> None:
        if (
            proof.verdict is not TarlVerdict.ALLOW
            or proof.launch_binding is None
            or proof.source_import is not None
        ):
            raise ValueError("Publication intent requires a launch-bound ALLOW proof")
        if not fullmatch("[0-9a-f]{32}", dispatch_id):
            raise ValueError("Invalid publication dispatch identifier")
        proof_json = proof.to_json()
        with self._lock:
            conn = self._connect()
            conn.execute("PRAGMA synchronous = EXTRA")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    """SELECT id, prev_hash, entry_hash FROM proofs
                       WHERE evaluated_at = ? AND verdict = 'ALLOW' AND proof_json = ?
                       ORDER BY id DESC LIMIT 1""",
                    (proof.evaluated_at, proof_json),
                ).fetchone()
                if (
                    row is None
                    or not row[1]
                    or row[2] != _entry_hash(row[1], proof_json)
                ):
                    raise ValueError("Stored publication decision unavailable")
                self._append_effect_event(
                    conn,
                    journal,
                    dispatch_id,
                    "intent",
                    "unresolved",
                    proof.launch_binding.run_id,
                    row[0],
                    row[2],
                    destination_integrity,
                )

    def finish_stdout(self, dispatch_id: str, outcome: str) -> None:
        """Append at most one host result for a stdout intent."""
        self._finish_effect(_STDOUT, dispatch_id, outcome)

    def finish_file_publication(self, dispatch_id: str, outcome: str) -> None:
        """Append at most one host result for a file publication intent."""
        self._finish_effect(_FILE_PUBLICATION, dispatch_id, outcome)

    def _finish_effect(self, journal: _Journal, dispatch_id: str, outcome: str) -> None:
        if outcome not in journal.outcomes:
            raise ValueError(f"Unsupported {journal.label} outcome")
        with self._lock:
            conn = self._connect()
            conn.execute("PRAGMA synchronous = EXTRA")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    f"SELECT run_id, proof_id, proof_hash{journal.destination_column} "
                    f"FROM {journal.table} WHERE dispatch_id = ? AND phase = 'intent'",
                    (dispatch_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"{journal.label.capitalize()} intent unavailable")
                self._append_effect_event(
                    conn, journal, dispatch_id, "outcome", outcome, *row
                )

    def stdout_report(self, expected_head: str | None = None) -> StdoutReport:
        """Verify stdout events, their lifecycle, and their linked TARL decisions."""
        return self._publication_report(_STDOUT, expected_head)

    def file_publication_report(
        self, expected_head: str | None = None
    ) -> PublicationReport:
        """Verify file publication events, destinations, and linked TARL decisions."""
        return self._publication_report(_FILE_PUBLICATION, expected_head)

    def _publication_report(
        self, journal: _Journal, expected_head: str | None
    ) -> PublicationReport:
        with self._lock:
            conn = self._connect()
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (journal.table,),
            ).fetchone()
            destination = (
                "e.destination_integrity" if journal.has_destination else "NULL"
            )
            rows = (
                conn.execute(
                    f"""SELECT e.id, e.dispatch_id, e.phase, e.outcome, e.recorded_at,
                               e.run_id, e.proof_id, e.proof_hash, {destination},
                               e.prev_hash, e.entry_hash, p.prev_hash, p.entry_hash, p.proof_json
                        FROM {journal.table} e LEFT JOIN proofs p ON p.id = e.proof_id
                        ORDER BY e.id"""
                ).fetchall()
                if exists
                else []
            )

        head = journal.genesis
        receipts: dict[str, PublicationReceipt] = {}
        for row in rows:
            (
                seq,
                dispatch_id,
                phase,
                outcome,
                recorded_at,
                run_id,
                proof_id,
                proof_hash,
                destination_integrity,
                previous,
                entry_hash,
                proof_previous,
                actual_hash,
                proof_json,
            ) = row
            record = _effect_record(
                journal,
                dispatch_id,
                phase,
                outcome,
                recorded_at,
                run_id,
                proof_id,
                proof_hash,
                destination_integrity,
            )
            if previous != head or entry_hash != _entry_hash(head, record):
                return PublicationReport(
                    False, head, error=f"Broken {journal.label} chain at row {seq}"
                )
            if journal.has_destination and (
                type(destination_integrity) is not str
                or not fullmatch("sha256-[0-9a-f]{64}", destination_integrity)
            ):
                return PublicationReport(
                    False, head, error=f"Invalid destination at row {seq}"
                )
            if (
                not proof_previous
                or proof_hash != actual_hash
                or _entry_hash(proof_previous, proof_json) != proof_hash
            ):
                return PublicationReport(
                    False, head, error=f"Broken decision link at row {seq}"
                )
            current = receipts.get(dispatch_id)
            if phase == "intent" and current is None and outcome == "unresolved":
                try:
                    proof = TarlProof.from_json(proof_json)
                except (TypeError, ValueError, KeyError):
                    return PublicationReport(
                        False, head, error=f"Invalid decision at row {seq}"
                    )
                if (
                    proof.verdict is not TarlVerdict.ALLOW
                    or proof.launch_binding is None
                    or proof.launch_binding.run_id != run_id
                    or proof.source_import is not None
                ):
                    return PublicationReport(
                        False, head, error=f"Invalid decision at row {seq}"
                    )
                if destination_integrity is None:
                    receipts[dispatch_id] = PublicationReceipt(
                        dispatch_id, run_id, proof_id, proof_hash, recorded_at
                    )
                else:
                    receipts[dispatch_id] = FilePublicationReceipt(
                        dispatch_id,
                        run_id,
                        proof_id,
                        proof_hash,
                        recorded_at,
                        destination_integrity=destination_integrity,
                    )
            elif (
                phase == "outcome"
                and current is not None
                and current.outcome == "unresolved"
                and outcome in journal.outcomes
                and (current.run_id, current.proof_id, current.proof_hash)
                == (run_id, proof_id, proof_hash)
                and getattr(current, "destination_integrity", None)
                == destination_integrity
            ):
                receipts[dispatch_id] = replace(
                    current, outcome=outcome, observed_at=recorded_at
                )
            else:
                return PublicationReport(
                    False, head, error=f"Invalid {journal.label} lifecycle at row {seq}"
                )
            head = entry_hash

        if expected_head is not None and head != expected_head:
            return PublicationReport(
                False,
                head,
                error=f"{journal.label.capitalize()} chain head differs from checkpoint",
            )
        return PublicationReport(True, head, tuple(receipts.values()))

    # ── Read ──────────────────────────────────────────────────────────────────

    def query(
        self,
        verdict: str | None = None,
        from_dt: str | None = None,
        to_dt: str | None = None,
        limit: int = 100,
        verifier=None,
    ) -> list[TarlProof]:
        """
        Query stored proofs, newest first.

        :param verdict:   Filter by verdict ("ALLOW", "DENY", or "ESCALATE").
        :param from_dt:   ISO-8601 lower bound on evaluated_at (inclusive).
        :param to_dt:     ISO-8601 upper bound on evaluated_at (inclusive).
        :param limit:     Maximum number of results (default 100).
        :param verifier:  Optional ProofVerifier.  When supplied, proofs whose
                          signature check returns False (cryptographically
                          invalid) are excluded from results.  Unsigned proofs
                          (signature="") are kept; only actively invalid
                          signatures are rejected.  Without a verifier, rows
                          are returned as-is from SQLite with no tamper check
                          — callers that need tamper-evidence must pass one.
        :returns:         List of TarlProof objects.
        """
        conditions: list[str] = []
        params: list = []
        if verdict:
            conditions.append("verdict = ?")
            params.append(verdict.upper())
        if from_dt:
            conditions.append("evaluated_at >= ?")
            params.append(from_dt)
        if to_dt:
            conditions.append("evaluated_at <= ?")
            params.append(to_dt)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        params.append(limit)
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                f"SELECT proof_json FROM proofs {where} "
                f"ORDER BY evaluated_at DESC LIMIT ?",
                params,
            ).fetchall()
        proofs = [TarlProof.from_json(row[0]) for row in rows]
        if verifier is not None:
            proofs = [
                p
                for p in proofs
                if verifier.verify(p).checks.get("signature") is not False
            ]
        return proofs

    def count(
        self,
        verdict: str | None = None,
        from_dt: str | None = None,
        to_dt: str | None = None,
    ) -> int:
        """Count proofs matching the given filters."""
        conditions: list[str] = []
        params: list = []
        if verdict:
            conditions.append("verdict = ?")
            params.append(verdict.upper())
        if from_dt:
            conditions.append("evaluated_at >= ?")
            params.append(from_dt)
        if to_dt:
            conditions.append("evaluated_at <= ?")
            params.append(to_dt)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                f"SELECT COUNT(*) FROM proofs {where}", params
            ).fetchone()
        return int(row[0]) if row else 0

    # ── Tamper-evidence ───────────────────────────────────────────────────────

    def head_hash(self) -> str:
        """Return the current chain head (latest entry_hash), or genesis if empty.

        Persist this externally as a checkpoint: a later ``verify_chain`` whose
        head differs from a trusted checkpoint reveals suffix rewriting even if
        the chain re-links internally."""
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT entry_hash FROM proofs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return str(row[0]) if row and row[0] else _GENESIS

    def verify_chain(self, expected_head: str | None = None) -> ChainVerification:
        """Walk the hash chain in insertion order and report its integrity.

        Detects record tampering (a modified ``proof_json`` no longer hashes to
        its stored ``entry_hash``), deletion/reordering (a record's ``prev_hash``
        no longer matches its predecessor's ``entry_hash``), and a tampered head.

        ``expected_head`` is a trusted external checkpoint (see :meth:`head_hash`
        and ``tarl audit checkpoint``). A chain that re-links internally but
        whose head differs from the checkpoint reveals suffix rewriting or
        truncation — the case the internal walk alone cannot catch.
        """
        result, _ = self._inspect_chain(expected_head)
        return result

    def verified_head(self) -> tuple[str, int]:
        """Return the verified head and record count from one read snapshot."""
        result, head = self._inspect_chain(None)
        if not result.valid:
            raise ValueError(result.reason)
        return head, result.length

    def _inspect_chain(
        self, expected_head: str | None
    ) -> tuple[ChainVerification, str]:
        prev = _GENESIS
        count = 0
        broken_at = None
        reason = ""
        with (
            self._lock,
            closing(
                self._connect().execute(
                    "SELECT id, proof_json, prev_hash, entry_hash FROM proofs ORDER BY id ASC"
                )
            ) as rows,
        ):
            for row_id, proof_json, prev_hash, entry_hash in rows:
                count += 1
                if broken_at is not None:
                    continue
                if prev_hash != prev:
                    broken_at = row_id
                    reason = "prev_hash does not match the preceding record (deletion, insertion, or reordering)"
                elif type(proof_json) is not str or entry_hash != _entry_hash(
                    prev, proof_json
                ):
                    broken_at = row_id
                    reason = "record contents do not match entry_hash (tampered)"
                else:
                    prev = entry_hash
        if broken_at is not None:
            return ChainVerification(False, count, broken_at, reason), prev
        if expected_head is not None and prev != expected_head:
            return (
                ChainVerification(
                    False,
                    count,
                    None,
                    f"chain head {prev!r} does not match the trusted checkpoint "
                    f"{expected_head!r} (suffix rewrite or truncation)",
                ),
                prev,
            )
        return ChainVerification(True, count), prev

    def admission_at_checkpoint(
        self,
        expected_head: str,
        *,
        run_id: str,
        policy_hash: str,
        original_context_hash: str,
        expected_records: int | None = None,
    ) -> tuple[str, TarlProof] | None:
        """Return the first matching ALLOW in the externally anchored prefix.

        One cursor provides both chain verification and proof selection from the
        same read snapshot. Records after the checkpoint are outside the result.
        """
        if fullmatch(r"sha256:[0-9a-f]{64}", expected_head) is None:
            raise ValueError("Invalid TARL checkpoint")
        if expected_head == _GENESIS:
            if expected_records is not None and expected_records != 0:
                raise ValueError(
                    "Archive record count does not match signed checkpoint"
                )
            return None
        selected = None
        previous = _GENESIS
        with self._lock:
            connection = self._connect()
            limit = connection.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
            connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, min(limit, 16 * 1024**2))
            try:
                with closing(
                    connection.execute(
                        "SELECT id, proof_json, prev_hash, entry_hash "
                        "FROM proofs ORDER BY id ASC"
                    )
                ) as rows:
                    for count, (row_id, proof_json, prev_hash, entry_hash) in enumerate(
                        rows, 1
                    ):
                        if (
                            type(proof_json) is not str
                            or prev_hash != previous
                            or entry_hash != _entry_hash(previous, proof_json)
                        ):
                            raise ValueError(
                                f"Invalid TARL chain link at record {row_id}"
                            )
                        previous = entry_hash
                        if selected is None:
                            proof = TarlProof.from_json(proof_json)
                            if (
                                proof.verdict is TarlVerdict.ALLOW
                                and proof.launch_binding is not None
                                and proof.launch_binding.run_id == run_id
                                and proof.policy_hash == policy_hash
                                and proof.original_context_hash == original_context_hash
                                and proof.source_import is None
                            ):
                                selected = (entry_hash, proof)
                        if entry_hash == expected_head:
                            if (
                                expected_records is not None
                                and count != expected_records
                            ):
                                raise ValueError(
                                    "Archive record count does not match signed checkpoint"
                                )
                            return selected
            finally:
                connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, limit)
        raise ValueError("Trusted checkpoint was not reached in the archive")

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def __enter__(self) -> TarlAuditArchive:
        return self

    def __exit__(self, *_) -> None:
        self.close()

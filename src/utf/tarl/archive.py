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
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from re import fullmatch

from utf.tarl.spec import TarlProof, TarlVerdict

# Genesis link for the per-archive hash chain (prev_hash of the first record).
_GENESIS = "sha256:" + hashlib.sha256(b"TARL-AUDIT-GENESIS").hexdigest()
_STDOUT_GENESIS = "sha256:" + hashlib.sha256(b"TARL-STDOUT-GENESIS-v1").hexdigest()
_STDOUT_OUTCOMES = ("flushed", "uncertain", "not_dispatched")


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
class StdoutReceipt:
    dispatch_id: str
    run_id: str
    proof_id: int
    proof_hash: str
    prepared_at: str
    outcome: str = "unresolved"
    observed_at: str | None = None


@dataclass(frozen=True)
class StdoutReport:
    valid: bool
    head: str
    receipts: tuple[StdoutReceipt, ...] = ()
    error: str = ""


def _stdout_record(
    dispatch_id: str,
    phase: str,
    outcome: str,
    recorded_at: str,
    run_id: str,
    proof_id: int,
    proof_hash: str,
) -> str:
    return json.dumps(
        [
            "thirsty.stdout.v1",
            dispatch_id,
            phase,
            outcome,
            recorded_at,
            run_id,
            proof_id,
            proof_hash,
        ],
        separators=(",", ":"),
    )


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
        self._lock_timeout_seconds = float(lock_timeout_seconds)
        self._path = db_path
        self._create = create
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
                else Path(self._path).absolute().as_uri() + "?mode=rw"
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
                CREATE TABLE IF NOT EXISTS stdout_events (
                    id INTEGER PRIMARY KEY,
                    dispatch_id TEXT NOT NULL,
                    phase TEXT NOT NULL CHECK(phase IN ('intent', 'outcome')),
                    outcome TEXT NOT NULL CHECK(
                        (phase = 'intent' AND outcome = 'unresolved') OR
                        (phase = 'outcome' AND outcome IN ('flushed', 'uncertain', 'not_dispatched'))
                    ),
                    recorded_at TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    proof_id INTEGER NOT NULL,
                    proof_hash TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    UNIQUE(dispatch_id, phase)
                );
            """)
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

    # ── Stdout observations ──────────────────────────────────────────────────

    @staticmethod
    def _append_stdout_event(
        conn: sqlite3.Connection,
        dispatch_id: str,
        phase: str,
        outcome: str,
        run_id: str,
        proof_id: int,
        proof_hash: str,
    ) -> None:
        recorded_at = datetime.now(UTC).isoformat()
        record = _stdout_record(
            dispatch_id, phase, outcome, recorded_at, run_id, proof_id, proof_hash
        )
        latest = conn.execute(
            "SELECT entry_hash FROM stdout_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev = latest[0] if latest else _STDOUT_GENESIS
        conn.execute(
            """INSERT INTO stdout_events
               (dispatch_id, phase, outcome, recorded_at, run_id, proof_id, proof_hash,
                prev_hash, entry_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dispatch_id,
                phase,
                outcome,
                recorded_at,
                run_id,
                proof_id,
                proof_hash,
                prev,
                _entry_hash(prev, record),
            ),
        )

    def prepare_stdout(self, proof: TarlProof, dispatch_id: str) -> None:
        """Commit an intent anchored to an already persisted launch decision."""
        if (
            proof.verdict is not TarlVerdict.ALLOW
            or proof.launch_binding is None
            or proof.source_import is not None
        ):
            raise ValueError("Stdout intent requires a launch-bound ALLOW proof")
        if not fullmatch("[0-9a-f]{32}", dispatch_id):
            raise ValueError("Invalid stdout dispatch identifier")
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
                    raise ValueError("Stored stdout decision unavailable")
                self._append_stdout_event(
                    conn,
                    dispatch_id,
                    "intent",
                    "unresolved",
                    proof.launch_binding.run_id,
                    row[0],
                    row[2],
                )

    def finish_stdout(self, dispatch_id: str, outcome: str) -> None:
        """Append at most one host result for an existing intent."""
        if outcome not in _STDOUT_OUTCOMES:
            raise ValueError("Unsupported stdout outcome")
        with self._lock:
            conn = self._connect()
            conn.execute("PRAGMA synchronous = EXTRA")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT run_id, proof_id, proof_hash FROM stdout_events "
                    "WHERE dispatch_id = ? AND phase = 'intent'",
                    (dispatch_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("Stdout intent unavailable")
                self._append_stdout_event(conn, dispatch_id, "outcome", outcome, *row)

    def stdout_report(self, expected_head: str | None = None) -> StdoutReport:
        """Verify stdout events, their lifecycle, and their linked TARL decisions."""
        with self._lock:
            conn = self._connect()
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'stdout_events'"
            ).fetchone()
            rows = (
                conn.execute(
                    """SELECT e.id, e.dispatch_id, e.phase, e.outcome, e.recorded_at,
                              e.run_id, e.proof_id, e.proof_hash, e.prev_hash, e.entry_hash,
                              p.prev_hash, p.entry_hash, p.proof_json
                       FROM stdout_events e LEFT JOIN proofs p ON p.id = e.proof_id
                       ORDER BY e.id"""
                ).fetchall()
                if exists
                else []
            )

        head = _STDOUT_GENESIS
        receipts: dict[str, StdoutReceipt] = {}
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
                previous,
                entry_hash,
                proof_previous,
                actual_hash,
                proof_json,
            ) = row
            record = _stdout_record(
                dispatch_id, phase, outcome, recorded_at, run_id, proof_id, proof_hash
            )
            if previous != head or entry_hash != _entry_hash(head, record):
                return StdoutReport(
                    False, head, error=f"Broken stdout chain at row {seq}"
                )
            if (
                not proof_previous
                or proof_hash != actual_hash
                or _entry_hash(proof_previous, proof_json) != proof_hash
            ):
                return StdoutReport(
                    False, head, error=f"Broken decision link at row {seq}"
                )
            current = receipts.get(dispatch_id)
            if phase == "intent" and current is None and outcome == "unresolved":
                try:
                    proof = TarlProof.from_json(proof_json)
                except (TypeError, ValueError, KeyError):
                    return StdoutReport(
                        False, head, error=f"Invalid decision at row {seq}"
                    )
                if (
                    proof.verdict is not TarlVerdict.ALLOW
                    or proof.launch_binding is None
                    or proof.launch_binding.run_id != run_id
                    or proof.source_import is not None
                ):
                    return StdoutReport(
                        False, head, error=f"Invalid decision at row {seq}"
                    )
                receipts[dispatch_id] = StdoutReceipt(
                    dispatch_id, run_id, proof_id, proof_hash, recorded_at
                )
            elif (
                phase == "outcome"
                and current is not None
                and current.outcome == "unresolved"
                and outcome in _STDOUT_OUTCOMES
                and (current.run_id, current.proof_id, current.proof_hash)
                == (run_id, proof_id, proof_hash)
            ):
                receipts[dispatch_id] = replace(
                    current, outcome=outcome, observed_at=recorded_at
                )
            else:
                return StdoutReport(
                    False, head, error=f"Invalid stdout lifecycle at row {seq}"
                )
            head = entry_hash

        if expected_head is not None and head != expected_head:
            return StdoutReport(
                False, head, error="Stdout chain head differs from checkpoint"
            )
        return StdoutReport(True, head, tuple(receipts.values()))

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
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, proof_json, prev_hash, entry_hash "
                "FROM proofs ORDER BY id ASC"
            ).fetchall()
        prev = _GENESIS
        for row_id, proof_json, prev_hash, entry_hash in rows:
            if prev_hash != prev:
                return ChainVerification(
                    False,
                    len(rows),
                    row_id,
                    "prev_hash does not match the preceding record "
                    "(deletion, insertion, or reordering)",
                )
            expected = _entry_hash(prev, proof_json)
            if entry_hash != expected:
                return ChainVerification(
                    False,
                    len(rows),
                    row_id,
                    "record contents do not match entry_hash (tampered)",
                )
            prev = entry_hash
        if expected_head is not None and prev != expected_head:
            return ChainVerification(
                False,
                len(rows),
                None,
                f"chain head {prev!r} does not match the trusted checkpoint "
                f"{expected_head!r} (suffix rewrite or truncation)",
            )
        return ChainVerification(True, len(rows))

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

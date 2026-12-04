"""Bounded storage and public selectors for shield incident reports."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from time import time
from uuid import uuid4

_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_REFERENCE = re.compile(r"[0-9a-f]{32}")
_RETENTION_SECONDS = 86_400
_RATE_WINDOW_SECONDS = 60
_REPORTS_PER_WINDOW = 4
_MAX_FOR_SUPERVISOR = 32
_MAX_PENDING = 256
_MAX_ROWS = 1024


def valid_selector_name(value: object) -> bool:
    return type(value) is str and _NAME.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class ReportSelectors:
    supervisor: str
    peer: str
    code: str
    evidence_ref: str

    def __post_init__(self) -> None:
        if not all(
            valid_selector_name(value)
            for value in (self.supervisor, self.peer, self.code)
        ):
            raise ValueError("invalid shield incident selector")
        if type(self.evidence_ref) is not str or not _REFERENCE.fullmatch(
            self.evidence_ref
        ):
            raise ValueError(
                "shield evidence reference must be 32 lowercase hexadecimal digits"
            )

    @classmethod
    def from_fields(cls, fields: Sequence[object]) -> ReportSelectors:
        if len(fields) != 4:
            raise ValueError("shield report requires four fixed selectors")
        supervisor, peer, code, evidence = fields
        if (
            type(supervisor) is not str
            or type(peer) is not str
            or type(code) is not str
            or type(evidence) is not str
        ):
            raise ValueError("shield report selectors must be string literals")
        return cls(supervisor, peer, code, evidence)

    @property
    def target(self) -> str:
        return f"shield-supervisor:{self.supervisor}"

    def wire_payload(self) -> str:
        return "\0".join((self.supervisor, self.peer, self.code, self.evidence_ref))

    def to_dict(self) -> dict[str, str]:
        return {
            "supervisor": self.supervisor,
            "peer": self.peer,
            "code": self.code,
            "evidence_ref": self.evidence_ref,
        }


def valid_report_identity(value: str) -> bool:
    """Check the bounded issuer and subject spelling used in the shield inbox."""
    return (
        bool(value)
        and len(value) <= 128
        and value.isprintable()
        and len(value.encode("utf-8")) <= 128
    )


@dataclass(frozen=True, slots=True)
class PendingReport:
    selectors: ReportSelectors
    issuer: str
    reporter: str
    run_id: str
    generation: str

    def __post_init__(self) -> None:
        for value in (self.issuer, self.reporter):
            if not valid_report_identity(value):
                raise ValueError("shield reporter identity exceeds the inbox limits")


class ReportQueueFull(RuntimeError):
    """A report would exceed a durable rate, backlog or retention limit."""


def _maintain(db: sqlite3.Connection) -> int:
    """Create the independent inbox table and purge expired rows in this transaction."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS shield_peer_reports ("
        "sequence INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, "
        "supervisor TEXT NOT NULL, peer TEXT NOT NULL, code TEXT NOT NULL, "
        "evidence_ref TEXT NOT NULL, reporter TEXT NOT NULL, issuer TEXT NOT NULL, "
        "run_id TEXT NOT NULL, generation TEXT NOT NULL, intent_id TEXT, "
        "queued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, "
        "acknowledged INTEGER NOT NULL DEFAULT 0 CHECK (acknowledged IN (0, 1)))"
    )
    now = int(time())
    db.execute("DELETE FROM shield_peer_reports WHERE expires_at <= ?", (now,))
    return now


def check_capacity(db: sqlite3.Connection, report: PendingReport) -> int:
    """Check exact queue and rate limits while holding the ledger write lock."""
    now = _maintain(db)
    rows, pending, routed, recent = db.execute(
        "SELECT COUNT(*), "
        "COUNT(CASE WHEN acknowledged = 0 THEN 1 END), "
        "COUNT(CASE WHEN acknowledged = 0 AND supervisor = ? THEN 1 END), "
        "COUNT(CASE WHEN issuer = ? AND reporter = ? AND queued_at > ? THEN 1 END) "
        "FROM shield_peer_reports",
        (
            report.selectors.supervisor,
            report.issuer,
            report.reporter,
            now - _RATE_WINDOW_SECONDS,
        ),
    ).fetchone()
    if recent >= _REPORTS_PER_WINDOW:
        raise ReportQueueFull("shield reporter rate limit reached")
    if rows >= _MAX_ROWS or pending >= _MAX_PENDING or routed >= _MAX_FOR_SUPERVISOR:
        raise ReportQueueFull("shield review inbox is full")
    return now


def enqueue(
    db: sqlite3.Connection, report: PendingReport, intent_id: str | None
) -> None:
    """Insert the report into the same transaction as its one-use debit."""
    now = check_capacity(db, report)
    selectors = report.selectors
    db.execute(
        "INSERT INTO shield_peer_reports (id, supervisor, peer, code, evidence_ref, "
        "reporter, issuer, run_id, generation, intent_id, queued_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            uuid4().hex,
            selectors.supervisor,
            selectors.peer,
            selectors.code,
            selectors.evidence_ref,
            report.reporter,
            report.issuer,
            report.run_id,
            report.generation,
            intent_id,
            now,
            now + _RETENTION_SECONDS,
        ),
    )


def read_reports(
    db: sqlite3.Connection, supervisor: str, limit: int
) -> list[dict[str, object]]:
    if not valid_selector_name(supervisor):
        raise ValueError("invalid shield report supervisor")
    if type(limit) is not int or not 1 <= limit <= _MAX_FOR_SUPERVISOR:
        raise ValueError(
            f"shield inbox limit must be between 1 and {_MAX_FOR_SUPERVISOR}"
        )
    _maintain(db)
    db.row_factory = sqlite3.Row
    rows = db.execute(
        "SELECT id, supervisor, peer, code, evidence_ref, reporter, issuer, "
        "run_id, generation, intent_id, queued_at, expires_at "
        "FROM shield_peer_reports WHERE supervisor = ? AND acknowledged = 0 "
        "ORDER BY sequence LIMIT ?",
        (supervisor, limit),
    )
    return [dict(row) for row in rows]


def acknowledge(db: sqlite3.Connection, supervisor: str, report_id: str) -> bool:
    if not valid_selector_name(supervisor):
        raise ValueError("invalid shield report supervisor")
    if type(report_id) is not str or not _REFERENCE.fullmatch(report_id):
        raise ValueError("invalid shield report ID")
    _maintain(db)
    receipt = db.execute(
        "UPDATE shield_peer_reports SET acknowledged = 1 WHERE supervisor = ? AND id = ?",
        (supervisor, report_id),
    )
    return receipt.rowcount == 1

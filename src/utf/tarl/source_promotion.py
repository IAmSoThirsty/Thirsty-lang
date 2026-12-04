"""Transactional draft and reviewer promotion for a disposable source store."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
from uuid import uuid4

from utf.tarl.authority import AuthorityClaim, AuthorityVerifier, VerifiedAuthority
from utf.tarl.broker import CapabilityBroker, CapabilityDenied
from utf.tarl.context import canonical_context_bytes, load_context_json
from utf.tarl.core import EOF, PolicyParser, SafeExpr
from utf.tarl.keystore import ROLE_AUTHORITY_ISSUER, KeyFile
from utf.tarl.optional_analysis import _check_policy_metadata, _condition_kind
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlPolicy, TarlProof
from utf.thirsty_lang.js_input import file_parts

MAX_SNAPSHOT_BYTES = 1_048_576
MAX_METADATA_BYTES = 65_536
_MAX_FILES = 64
_MAX_HISTORY = 64
_APPLICATION_ID = 0x54535031
_STORE_VERSION = 1
_ID = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_POLICY_FIELDS = {
    "action": "string",
    "target": "string",
    "authority": "string",
    "authority_subject": "string",
    "authority_authenticated": "bool",
    "base_revision": "string",
    "base_digest": "string",
    "candidate_digest": "string",
    "draft_author": "string",
    "review_digest": "string",
}
_TABLES = """
CREATE TABLE revisions (
    id TEXT PRIMARY KEY, digest TEXT NOT NULL, snapshot BLOB NOT NULL,
    parent TEXT REFERENCES revisions(id), receipt BLOB
);
CREATE TABLE store (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    id TEXT NOT NULL, head TEXT NOT NULL REFERENCES revisions(id),
    halted INTEGER NOT NULL DEFAULT 0 CHECK(halted IN (0, 1)),
    policy TEXT NOT NULL, draft_key_id TEXT NOT NULL, draft_key BLOB NOT NULL,
    review_key_id TEXT NOT NULL, review_key BLOB NOT NULL
);
CREATE TABLE drafts (
    id TEXT PRIMARY KEY, base TEXT NOT NULL REFERENCES revisions(id),
    digest TEXT NOT NULL, snapshot BLOB NOT NULL, author TEXT NOT NULL
);
CREATE TABLE spends (digest BLOB PRIMARY KEY) WITHOUT ROWID;
"""


class SourceStoreDenied(ValueError):
    """The store refused a request or could not confirm the outcome."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _identified(value: object, name: str, pattern: re.Pattern[str] = _ID) -> None:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise SourceStoreDenied(f"invalid {name}")


def _label(value: str) -> bool:
    return (
        type(value) is str
        and 0 < len(value) <= 128
        and value.isprintable()
        and len(value.encode("utf-8")) <= 128
    )


def _shape(value: object, *keys: str) -> dict:
    if type(value) is not dict or set(value) != set(keys):
        raise SourceStoreDenied("invalid source-store document fields")
    return value


@dataclass(frozen=True, slots=True)
class SourceSnapshot:
    """Canonical name-to-text bundle, with exact UTF-8 file contents."""

    data: bytes

    @classmethod
    def from_json(cls, text: str) -> SourceSnapshot:
        if len(text.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise SourceStoreDenied("source snapshot exceeds its byte limit")
        return cls(canonical_context_bytes(load_context_json(text)))

    def __post_init__(self) -> None:
        if type(self.data) is not bytes or len(self.data) > MAX_SNAPSHOT_BYTES:
            raise SourceStoreDenied("source snapshot exceeds its byte limit")
        entries = self.files()
        if (
            type(entries) is not dict
            or not 1 <= len(entries) <= _MAX_FILES
            or any(type(text) is not str for text in entries.values())
            or canonical_context_bytes(entries) != self.data
        ):
            raise SourceStoreDenied(
                "source snapshot requires a canonical nonempty path-to-text map"
            )
        seen: dict[str, str] = {}
        for path in entries:
            parts = file_parts(path)
            for index in range(1, len(parts) + 1):
                prefix = "/".join(parts[:index])
                folded = unicodedata.normalize("NFC", prefix).casefold()
                if seen.setdefault(folded, prefix) != prefix:
                    raise SourceStoreDenied(
                        "source paths alias under portable case or normalization"
                    )
                if index < len(parts) and prefix in entries:
                    raise SourceStoreDenied("source path conflicts with a directory")

    def files(self) -> dict[str, str]:
        return cast(dict[str, str], load_context_json(self.data.decode("utf-8")))

    @property
    def digest(self) -> str:
        return _sha(self.data)


@dataclass(frozen=True, slots=True)
class Revision:
    store_id: str
    revision: str
    digest: str

    def __post_init__(self) -> None:
        _identified(self.store_id, "source store ID")
        _identified(self.revision, "source revision ID")
        _identified(self.digest, "source digest", _DIGEST)


@dataclass(frozen=True, slots=True)
class Draft:
    draft_id: str
    base: Revision
    candidate_digest: str
    author: str

    def __post_init__(self) -> None:
        _identified(self.draft_id, "draft ID")
        _identified(self.candidate_digest, "candidate digest", _DIGEST)
        if type(self.base) is not Revision or not _label(self.author):
            raise SourceStoreDenied("invalid source draft provenance")


@dataclass(frozen=True, slots=True)
class ReviewCheck:
    name: str
    passed: bool
    receipt_sha256: str

    def __post_init__(self) -> None:
        if not _label(self.name) or self.passed is not True:
            raise SourceStoreDenied("promotion requires a passing named review check")
        _identified(self.receipt_sha256, "review check receipt digest", _DIGEST)


@dataclass(frozen=True, slots=True)
class PromotionReview:
    draft: Draft
    checks: tuple[ReviewCheck, ...]

    def __post_init__(self) -> None:
        if (
            type(self.draft) is not Draft
            or type(self.checks) is not tuple
            or not 1 <= len(self.checks) <= _MAX_FILES
            or any(type(check) is not ReviewCheck for check in self.checks)
            or len({check.name for check in self.checks}) != len(self.checks)
        ):
            raise SourceStoreDenied("promotion requires distinct passing review checks")

    @classmethod
    def from_json(cls, text: str) -> PromotionReview:
        if len(text.encode("utf-8")) > MAX_METADATA_BYTES:
            raise SourceStoreDenied("promotion review exceeds its byte limit")
        parsed = _shape(load_context_json(text), "draft", "checks")
        draft = _shape(
            parsed["draft"], "draft_id", "base", "candidate_digest", "author"
        )
        base = Revision(**_shape(draft["base"], "store_id", "revision", "digest"))
        if (
            type(parsed["checks"]) is not list
            or not 1 <= len(parsed["checks"]) <= _MAX_FILES
        ):
            raise SourceStoreDenied(
                "promotion requires a bounded list of review checks"
            )
        return cls(
            Draft(draft["draft_id"], base, draft["candidate_digest"], draft["author"]),
            tuple(
                ReviewCheck(**_shape(check, "name", "passed", "receipt_sha256"))
                for check in parsed["checks"]
            ),
        )

    @property
    def digest(self) -> str:
        return _sha(canonical_context_bytes(asdict(self)))


def draft_grant(base: Revision) -> str:
    return f"source-store:v1:draft:{base.store_id}:{base.revision}:{base.digest}"


def promotion_grant(review: PromotionReview) -> str:
    return f"source-store:v1:promote:{review.draft.base.store_id}:{review.digest}"


def _policy(text: str) -> TarlPolicy:
    if len(text.encode("utf-8")) > MAX_METADATA_BYTES:
        raise SourceStoreDenied("source-store policy exceeds its byte limit")
    policy = PolicyParser.parse(text)
    _check_policy_metadata(policy)
    if not 1 <= len(policy.rules) <= _MAX_FILES:
        raise SourceStoreDenied("source-store policy requires a bounded rule set")
    literals: set[str] = set()
    grants: set[str] = set()
    for rule in policy.rules:
        parser = SafeExpr(PolicyParser._tokenize(rule.condition))
        expression = parser.parse_expr()
        if (
            parser.current().type != EOF
            or _condition_kind(
                expression, _POLICY_FIELDS, literals, disclosure_grants=grants
            )
            != "bool"
        ):
            raise SourceStoreDenied("unsupported source-store policy condition")
    return policy


def _key(key: KeyFile) -> bytes:
    if key.role != ROLE_AUTHORITY_ISSUER or key.has_private or not _label(key.key_id):
        raise SourceStoreDenied(
            "source store requires a public-only authority issuer key"
        )
    key.public_key()
    return key.public_bytes()


class SourceStore:
    """One trusted local database for immutable source and compare-and-swap promotion."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path).absolute()

    @classmethod
    def initialize(
        cls,
        path: Path,
        first: SourceSnapshot,
        policy: str,
        draft_issuer: KeyFile,
        review_issuer: KeyFile,
    ) -> SourceStore:
        store = cls(path)
        if type(first) is not SourceSnapshot:
            raise SourceStoreDenied("expected a validated source snapshot")
        draft_key, review_key = _key(draft_issuer), _key(review_issuer)
        if draft_key == review_key or draft_issuer.key_id == review_issuer.key_id:
            raise SourceStoreDenied(
                "draft and promotion issuer keys must be independent"
            )
        runtime = TarlRuntime(_policy(policy))
        try:
            if not runtime.ensure_context_schema():
                raise SourceStoreDenied(
                    "source-store policy schema could not be derived"
                )
        finally:
            runtime.shutdown()
        if store.path.exists() or store.path.is_symlink():
            raise SourceStoreDenied("source store already exists")
        root = Revision(uuid4().hex, uuid4().hex, first.digest)
        # Publish a fully initialized database under an unused name, without replacing an existing store.
        try:
            with TemporaryDirectory(
                dir=store.path.parent, prefix=".thirsty-source-"
            ) as work:
                candidate = Path(work) / "store.sqlite3"
                with closing(sqlite3.connect(candidate)) as db, db:
                    db.execute("PRAGMA synchronous = EXTRA")
                    db.execute("PRAGMA foreign_keys = ON")
                    db.executescript(_TABLES)
                    db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
                    db.execute(f"PRAGMA user_version = {_STORE_VERSION}")
                    db.execute(
                        "INSERT INTO revisions VALUES (?, ?, ?, NULL, NULL)",
                        (root.revision, root.digest, first.data),
                    )
                    db.execute(
                        "INSERT INTO store VALUES (1, ?, ?, 0, ?, ?, ?, ?, ?)",
                        (
                            root.store_id,
                            root.revision,
                            policy,
                            draft_issuer.key_id,
                            draft_key,
                            review_issuer.key_id,
                            review_key,
                        ),
                    )
                os.chmod(candidate, 0o600)
                os.link(candidate, store.path)
        except FileExistsError as exc:
            raise SourceStoreDenied("source store already exists") from exc
        except (OSError, sqlite3.Error) as exc:
            raise SourceStoreDenied(
                "source store initialization failed; inspect the selected path"
            ) from exc
        return store

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        if self.path.is_symlink() or not self.path.is_file():
            raise SourceStoreDenied("expected an existing local source-store file")
        mode = "rw" if write else "ro"
        try:
            with closing(
                sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)
            ) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                if write:
                    db.execute("PRAGMA synchronous = EXTRA")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if (
                    db.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION_ID
                    or db.execute("PRAGMA user_version").fetchone()[0] != _STORE_VERSION
                ):
                    raise SourceStoreDenied("unrecognized source store")
                yield db
        except (OSError, sqlite3.Error) as exc:
            raise SourceStoreDenied(
                "source-store I/O unconfirmed; inspect the store head"
            ) from exc

    @staticmethod
    def _state(db: sqlite3.Connection) -> sqlite3.Row:
        row = db.execute("SELECT * FROM store").fetchone()
        if not isinstance(row, sqlite3.Row):
            raise SourceStoreDenied("source-store metadata is missing")
        return row

    @staticmethod
    def _snapshot(blob: bytes, expected: str) -> SourceSnapshot:
        if _sha(blob) != expected:
            raise SourceStoreDenied("stored source bytes differ from their digest")
        return SourceSnapshot(blob)

    @classmethod
    def _head(
        cls, db: sqlite3.Connection, state: sqlite3.Row
    ) -> tuple[Revision, SourceSnapshot, bytes | None]:
        row = db.execute(
            "SELECT * FROM revisions WHERE id = ?", (state["head"],)
        ).fetchone()
        if row is None:
            raise SourceStoreDenied("protected head revision is missing")
        return (
            Revision(state["id"], row["id"], row["digest"]),
            cls._snapshot(row["snapshot"], row["digest"]),
            row["receipt"],
        )

    def head(self, *, include_source: bool = False) -> dict:
        with self._db() as db:
            state = self._state(db)
            revision, snapshot, receipt = self._head(db, state)
            result = {
                "revision": asdict(revision),
                "halted": bool(state["halted"]),
                "promotion": (
                    load_context_json(receipt.decode("utf-8"))
                    if receipt is not None
                    else None
                ),
            }
            if include_source:
                result["files"] = snapshot.files()
            return result

    @classmethod
    def _draft(
        cls, db: sqlite3.Connection, store_id: str, draft_id: str
    ) -> tuple[Draft, SourceSnapshot]:
        _identified(draft_id, "draft ID")
        row = db.execute(
            "SELECT d.*, r.digest AS base_digest FROM drafts d JOIN revisions r ON d.base = r.id WHERE d.id = ?",
            (draft_id,),
        ).fetchone()
        if row is None:
            raise SourceStoreDenied("unknown source draft")
        draft = Draft(
            row["id"],
            Revision(store_id, row["base"], row["base_digest"]),
            row["digest"],
            row["author"],
        )
        return draft, cls._snapshot(row["snapshot"], row["digest"])

    def inspect_draft(self, draft_id: str) -> tuple[Draft, SourceSnapshot]:
        with self._db() as db:
            return self._draft(db, self._state(db)["id"], draft_id)

    def halt(self) -> None:
        """Trusted operator control; close admission permanently for this fixture."""
        with self._db(write=True) as db:
            self._state(db)
            db.execute("UPDATE store SET halted = 1")
            db.commit()

    @staticmethod
    def _authorize(
        state: sqlite3.Row,
        lane: str,
        claim: AuthorityClaim,
        scope: str,
        base: Revision,
        candidate_digest: str,
        draft_author: str | None = None,
        review_digest: str = "",
    ) -> tuple[VerifiedAuthority, TarlProof]:
        if state["halted"]:
            raise SourceStoreDenied("source-store admission is halted")
        key_prefix = "draft" if lane == "draft" else "review"
        verifier = AuthorityVerifier().add_ed25519_key(
            state[f"{key_prefix}_key_id"], state[f"{key_prefix}_key"]
        )
        verified = verifier.verify(claim)
        authority = verified.authority
        if not verified.valid or authority is None or authority.expires_at is None:
            raise SourceStoreDenied(
                f"{lane} requires a verified expiring claim from its pinned issuer"
            )
        if not _label(authority.subject) or not authority.has_grant(scope):
            raise SourceStoreDenied(f"missing exact source-store {lane} grant")
        if draft_author is not None and (
            unicodedata.normalize("NFC", authority.subject).casefold()
            == unicodedata.normalize("NFC", draft_author).casefold()
        ):
            raise SourceStoreDenied("reviewer must be independent of the draft author")
        runtime = TarlRuntime(_policy(state["policy"]))
        try:
            if not runtime.ensure_context_schema():
                raise SourceStoreDenied(
                    "source-store policy schema could not be derived"
                )
            decision = CapabilityBroker(
                runtime, authority=authority, require_authenticated=True
            ).require(
                lane,
                f"shield-source:{state['id']}",
                base_revision=base.revision,
                base_digest=base.digest,
                candidate_digest=candidate_digest,
                draft_author=draft_author or authority.subject,
                review_digest=review_digest,
            )
            return authority, decision.proof
        except CapabilityDenied as exc:
            raise SourceStoreDenied(f"TARL denied source-store {lane}") from exc
        finally:
            runtime.shutdown()

    @classmethod
    def _require_base(
        cls, db: sqlite3.Connection, state: sqlite3.Row, base: Revision
    ) -> None:
        if state["halted"]:
            raise SourceStoreDenied("source-store admission is halted")
        if cls._head(db, state)[0] != base:
            raise SourceStoreDenied("source-store base revision is stale")

    @staticmethod
    def _require_configuration(observed: sqlite3.Row, current: sqlite3.Row) -> None:
        if any(
            observed[field] != current[field]
            for field in (
                "id",
                "policy",
                "draft_key_id",
                "draft_key",
                "review_key_id",
                "review_key",
            )
        ):
            raise SourceStoreDenied(
                "source-store policy or issuer configuration changed"
            )

    @staticmethod
    def _spend(
        db: sqlite3.Connection, credential: VerifiedAuthority, scope: str
    ) -> None:
        if credential.credential_digest is None:
            raise SourceStoreDenied("source-store grant has no verified identity")
        spend = hashlib.sha256(
            b"thirsty.source-store.v1\0" + credential.credential_digest + scope.encode()
        ).digest()
        changed = db.execute(
            "INSERT INTO spends VALUES (?) ON CONFLICT DO NOTHING", (spend,)
        )
        if changed.rowcount != 1:
            raise SourceStoreDenied("source-store grant already spent")

    def stage(
        self, base: Revision, candidate: SourceSnapshot, claim: AuthorityClaim
    ) -> Draft:
        if type(candidate) is not SourceSnapshot or candidate.digest == base.digest:
            raise SourceStoreDenied("draft requires a changed source snapshot")
        with self._db() as db:
            observed = self._state(db)
            self._require_base(db, observed, base)
        scope = draft_grant(base)
        authority, _ = self._authorize(
            observed, "draft", claim, scope, base, candidate.digest
        )
        draft = Draft(uuid4().hex, base, candidate.digest, authority.subject)
        with self._db(write=True) as db:
            current = self._state(db)
            self._require_configuration(observed, current)
            self._require_base(db, current, base)
            with AuthorityVerifier.admission_guard(authority) as error:
                if error is not None:
                    raise SourceStoreDenied(
                        "draft authority expired or was revoked before commit"
                    )
                if (
                    db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
                    >= _MAX_HISTORY
                ):
                    raise SourceStoreDenied("source-store draft limit reached")
                self._spend(db, authority, scope)
                db.execute(
                    "INSERT INTO drafts VALUES (?, ?, ?, ?, ?)",
                    (
                        draft.draft_id,
                        base.revision,
                        draft.candidate_digest,
                        candidate.data,
                        draft.author,
                    ),
                )
                db.commit()
        return draft

    def promote(self, review: PromotionReview, claim: AuthorityClaim) -> Revision:
        if type(review) is not PromotionReview:
            raise SourceStoreDenied("promotion requires exact review evidence")
        draft = review.draft
        scope = promotion_grant(review)
        with self._db() as db:
            observed = self._state(db)
            self._require_base(db, observed, draft.base)
            if self._draft(db, observed["id"], draft.draft_id)[0] != draft:
                raise SourceStoreDenied(
                    "review evidence does not match the immutable draft"
                )
        authority, proof = self._authorize(
            observed,
            "promote",
            claim,
            scope,
            draft.base,
            draft.candidate_digest,
            draft.author,
            review.digest,
        )
        revision = Revision(draft.base.store_id, uuid4().hex, draft.candidate_digest)
        receipt = canonical_context_bytes(
            {
                "review": asdict(review),
                "review_digest": review.digest,
                "reviewer": authority.subject,
                "issuer": authority.key_id,
                "policy_hash": proof.policy_hash,
                "context_hash": proof.canonical_context_hash,
                "matched_rule": proof.rule_index,
            }
        )
        with self._db(write=True) as db:
            state = self._state(db)
            self._require_configuration(observed, state)
            self._require_base(db, state, draft.base)
            stored, candidate = self._draft(db, state["id"], draft.draft_id)
            if stored != draft:
                raise SourceStoreDenied("reviewed draft changed before promotion")
            with AuthorityVerifier.admission_guard(authority) as error:
                if error is not None:
                    raise SourceStoreDenied(
                        "promotion authority expired or was revoked before commit"
                    )
                if (
                    db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]
                    >= _MAX_HISTORY
                ):
                    raise SourceStoreDenied("source-store revision limit reached")
                self._spend(db, authority, scope)
                db.execute(
                    "INSERT INTO revisions VALUES (?, ?, ?, ?, ?)",
                    (
                        revision.revision,
                        revision.digest,
                        candidate.data,
                        draft.base.revision,
                        receipt,
                    ),
                )
                changed = db.execute(
                    "UPDATE store SET head = ? WHERE head = ? AND halted = 0",
                    (revision.revision, draft.base.revision),
                )
                if changed.rowcount != 1:
                    raise SourceStoreDenied(
                        "source-store head changed before promotion"
                    )
                db.commit()
        return revision

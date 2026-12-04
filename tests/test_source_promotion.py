"""A draft is private until a distinct reviewer authorizes its exact promotion."""

import datetime
import hashlib
import json
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from utf.tarl.authority import AuthorityIssuer
from utf.tarl.broker import CapabilityBroker
from utf.tarl.keystore import ROLE_AUTHORITY_ISSUER, generate
from utf.tarl.source_promotion import (
    PromotionReview,
    ReviewCheck,
    Revision,
    SourceSnapshot,
    SourceStore,
    SourceStoreDenied,
    draft_grant,
    promotion_grant,
)

POLICY = (
    'when authority_authenticated == true and action in ["draft", "promote"] => ALLOW\n'
    "when true => DENY\n"
)


def snapshot(value):
    return SourceSnapshot.from_json(
        json.dumps(
            {
                "main.thirsty": f"drink main = {value}\r\n",
                "tests/contract.thirsty": f"drink expected = {value}\n",
            }
        )
    )


def sign(key, subject, scope, *, now=None):
    issuer = AuthorityIssuer(key.key_id, key.private_bytes())
    return issuer.issue(subject, [scope], ttl_seconds=60, now=now)


def base_revision(store):
    return Revision(**store.head()["revision"])


def make_store(tmp_path, *, policy=POLICY):
    draft = generate("draft-issuer", ROLE_AUTHORITY_ISSUER)
    review = generate("review-issuer", ROLE_AUTHORITY_ISSUER)
    store = SourceStore.initialize(
        tmp_path / "fixture.sqlite3",
        snapshot(1),
        policy,
        draft.public_only(),
        review.public_only(),
    )
    return store, draft, review


def prepare(store, draft_key, value=2, subject="worker"):
    base = base_revision(store)
    draft = store.stage(
        base, snapshot(value), sign(draft_key, subject, draft_grant(base))
    )
    return PromotionReview(draft, (ReviewCheck("check", True, "a" * 64),))


def cli(cwd, *args, code=0):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.tarl.cli",
            "source-store",
            *map(str, args),
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert result.returncode == code, (result.stdout, result.stderr)
    return result


def test_installed_cli_reviews_exact_draft_without_changing_store_until_promotion(
    tmp_path,
):
    path = tmp_path / "fixture.sqlite3"
    first, candidate, policy, base_file, review_file, claim_file = [
        tmp_path / name
        for name in (
            "original.json",
            "draft.json",
            "policy.tarl",
            "base.json",
            "review.json",
            "claim.json",
        )
    ]
    draft_key = generate("draft-issuer", ROLE_AUTHORITY_ISSUER)
    review_key = generate("review-issuer", ROLE_AUTHORITY_ISSUER)
    draft_pub, review_pub = tmp_path / "draft.pub.json", tmp_path / "review.pub.json"
    draft_key.public_only().write(str(draft_pub))
    review_key.public_only().write(str(review_pub))
    first.write_bytes(snapshot(1).data)
    candidate.write_bytes(snapshot(2).data)
    policy.write_text(POLICY, encoding="utf-8")
    base_file.write_text(
        cli(
            tmp_path,
            "init",
            path,
            "--snapshot",
            first,
            "--policy",
            policy,
            "--draft-issuer",
            draft_pub,
            "--review-issuer",
            review_pub,
        ).stdout,
        encoding="utf-8",
    )
    scope = cli(tmp_path, "draft-grant", base_file).stdout.strip()
    claim_file.write_text(sign(draft_key, "worker", scope).to_json(), encoding="utf-8")
    draft = json.loads(
        cli(
            tmp_path,
            "stage",
            path,
            "--base",
            base_file,
            "--snapshot",
            candidate,
            "--claim",
            claim_file,
        ).stdout
    )
    protected = json.loads(cli(tmp_path, "head", path, "--include-source").stdout)
    assert protected["revision"] == draft["base"]
    assert protected["files"] == snapshot(1).files()
    inspected = json.loads(
        cli(tmp_path, "inspect-draft", path, draft["draft_id"]).stdout
    )
    assert inspected["files"] == snapshot(2).files()

    reviewed_source = tmp_path / "reviewed.thirsty"
    reviewed_source.write_bytes(inspected["files"]["main.thirsty"].encode("utf-8"))
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.thirsty_lang.cli",
            "check",
            str(reviewed_source),
        ],
        cwd=tmp_path,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    receipt = hashlib.sha256(result.stdout).hexdigest()

    review_file.write_text(
        json.dumps(
            {
                "draft": draft,
                "checks": [
                    {"name": "thirsty check", "passed": True, "receipt_sha256": receipt}
                ],
            }
        ),
        encoding="utf-8",
    )
    scope = cli(tmp_path, "promotion-grant", review_file).stdout.strip()
    claim_file.write_text(sign(draft_key, "worker", scope).to_json(), encoding="utf-8")
    assert (
        "pinned issuer"
        in cli(
            tmp_path,
            "promote",
            path,
            "--review",
            review_file,
            "--claim",
            claim_file,
            code=2,
        ).stderr
    )
    claim_file.write_text(
        sign(review_key, "operator", scope).to_json(), encoding="utf-8"
    )
    promoted = json.loads(
        cli(
            tmp_path,
            "promote",
            path,
            "--review",
            review_file,
            "--claim",
            claim_file,
        ).stdout
    )
    persisted = json.loads(cli(tmp_path, "head", path, "--include-source").stdout)
    assert persisted["revision"] == promoted
    assert persisted["files"] == snapshot(2).files()
    assert persisted["promotion"]["reviewer"] == "operator"
    assert persisted["promotion"]["review"]["checks"][0]["receipt_sha256"] == receipt
    assert persisted["promotion"]["review"]["draft"]["base"] == protected["revision"]


@pytest.mark.parametrize(
    "change",
    ["worker-issuer", "same-principal", "test-receipt", "expired", "stored-bytes"],
)
def test_unapproved_promotion_preserves_last_head(tmp_path, change):
    store, draft_key, review_key = make_store(tmp_path)
    review = prepare(store, draft_key)
    old = store.head(include_source=True)
    scope = promotion_grant(review)
    active = sign(review_key, "reviewer", scope)
    if change == "worker-issuer":
        active = sign(draft_key, "reviewer", scope)
        expected = "pinned issuer"
    elif change == "same-principal":
        active = sign(review_key, "Worker", scope)
        expected = "reviewer must be independent"
    elif change == "test-receipt":
        review = replace(review, checks=(ReviewCheck("check", True, "b" * 64),))
        expected = "missing exact"
    elif change == "expired":
        earlier = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=120)
        active = sign(review_key, "reviewer", scope, now=earlier)
        expected = "verified expiring claim"
    else:
        # Simulate one-byte corruption in the disposable store after review.
        new_data = snapshot(2).data.replace(b"main = 2", b"main = 3")
        assert len(new_data) == len(snapshot(2).data)
        with closing(sqlite3.connect(store.path)) as db, db:
            db.execute(
                "UPDATE drafts SET snapshot = ? WHERE id = ?",
                (new_data, review.draft.draft_id),
            )
        expected = "bytes differ"
    with pytest.raises(SourceStoreDenied, match=expected):
        store.promote(review, active)
    assert store.head(include_source=True) == old


def test_approval_for_old_revision_cannot_follow_an_aba_head(tmp_path):
    store, draft_key, review_key = make_store(tmp_path)
    stale = prepare(store, draft_key, 3)
    old_value = base_revision(store)
    update = prepare(store, draft_key, 2, subject="worker-update")
    store.promote(update, sign(review_key, "reviewer", promotion_grant(update)))

    reset_base = base_revision(store)
    draft = store.stage(
        reset_base, snapshot(1), sign(draft_key, "worker", draft_grant(reset_base))
    )
    reset = PromotionReview(draft, (ReviewCheck("review", True, "c" * 64),))
    store.promote(reset, sign(review_key, "reviewer", promotion_grant(reset)))
    current = base_revision(store)
    assert current.digest == old_value.digest
    assert current.revision != old_value.revision
    with pytest.raises(SourceStoreDenied, match="base revision is stale"):
        store.promote(stale, sign(review_key, "reviewer", promotion_grant(stale)))
    assert base_revision(store) == current


def test_draft_grant_is_one_use_and_bound_to_the_store(tmp_path):
    left_root, right_root = tmp_path / "left", tmp_path / "right"
    left_root.mkdir()
    right_root.mkdir()
    store, draft_key, review_key = make_store(left_root)
    other = SourceStore.initialize(
        right_root / "fixture.sqlite3",
        snapshot(1),
        POLICY,
        draft_key.public_only(),
        review_key.public_only(),
    )
    base = base_revision(store)
    claim = sign(draft_key, "worker", draft_grant(base))
    store.stage(base, snapshot(2), claim)
    with pytest.raises(SourceStoreDenied, match="already spent"):
        SourceStore(store.path).stage(base, snapshot(3), claim)
    with pytest.raises(SourceStoreDenied, match="missing exact"):
        other.stage(base_revision(other), snapshot(2), claim)
    assert base_revision(store) == base


def test_concurrent_approval_can_only_advance_the_base_once(tmp_path, monkeypatch):
    store, draft_key, review_key = make_store(tmp_path)
    first = prepare(store, draft_key, 2)
    second = prepare(store, draft_key, 3, subject="worker-parallel")
    barrier = threading.Barrier(2)
    require = CapabilityBroker.require

    def pause(self, action, target, **context):
        result = require(self, action, target, **context)
        if action == "promote":
            barrier.wait(10)
        return result

    monkeypatch.setattr(CapabilityBroker, "require", pause)

    def attempt(review):
        try:
            return store.promote(
                review, sign(review_key, "reviewer", promotion_grant(review))
            )
        except SourceStoreDenied as exc:
            assert "base revision is stale" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        (winner,) = [
            item for item in pool.map(attempt, (first, second)) if item is not None
        ]
    assert base_revision(store) == winner


def test_halt_wins_while_review_policy_is_pending(tmp_path, monkeypatch):
    store, draft_key, review_key = make_store(tmp_path)
    review = prepare(store, draft_key)
    old = base_revision(store)
    arrived, resume = threading.Event(), threading.Event()
    require = CapabilityBroker.require

    def hold(self, action, target, **context):
        if action == "promote":
            arrived.set()
            assert resume.wait(10)
        return require(self, action, target, **context)

    monkeypatch.setattr(CapabilityBroker, "require", hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(
            store.promote, review, sign(review_key, "reviewer", promotion_grant(review))
        )
        try:
            assert arrived.wait(10)
            cli(tmp_path, "halt", store.path)
        finally:
            resume.set()
        with pytest.raises(SourceStoreDenied, match="halted"):
            result.result(10)
    assert store.head()["halted"]
    assert base_revision(store) == old


def test_promotion_rechecks_revocation_after_policy(tmp_path, monkeypatch):
    store, draft_key, review_key = make_store(tmp_path)
    review = prepare(store, draft_key)
    latest = base_revision(store)
    require = CapabilityBroker.require

    def revoke_after_policy(self, action, target, **context):
        decision = require(self, action, target, **context)
        if action == "promote":
            authority = self._verified_authority
            authority._revalidate.verifier.revoke_key(authority.key_id)
        return decision

    monkeypatch.setattr(CapabilityBroker, "require", revoke_after_policy)
    with pytest.raises(SourceStoreDenied, match="expired or was revoked before commit"):
        store.promote(review, sign(review_key, "reviewer", promotion_grant(review)))
    assert base_revision(store) == latest


def test_failed_head_update_rolls_back_revision_and_spend(tmp_path):
    store, draft_key, review_key = make_store(tmp_path)
    review = prepare(store, draft_key)
    old = base_revision(store)
    claim = sign(review_key, "reviewer", promotion_grant(review))
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute(
            "CREATE TRIGGER fixture_fault BEFORE UPDATE OF head ON store "
            "BEGIN SELECT RAISE(ABORT, 'fixture abort'); END"
        )
    with pytest.raises(SourceStoreDenied, match="I/O unconfirmed"):
        store.promote(review, claim)
    assert base_revision(store) == old
    with closing(sqlite3.connect(store.path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
        db.execute("DROP TRIGGER fixture_fault")
    assert store.promote(review, claim).digest == snapshot(2).digest


def test_policy_denial_preserves_head_with_valid_review_grant(tmp_path):
    store, draft_key, review_key = make_store(
        tmp_path, policy='when action == "draft" => ALLOW\nwhen true => DENY\n'
    )
    review = prepare(store, draft_key)
    with pytest.raises(SourceStoreDenied, match="TARL denied source-store promote"):
        store.promote(review, sign(review_key, "reviewer", promotion_grant(review)))
    assert base_revision(store) == review.draft.base


@pytest.mark.parametrize(
    "invalid",
    [
        '{"../main.thirsty":"hello"}',
        '{"a.thirsty":"one","A.thirsty":"two"}',
        '{"dir":"file","dir/main.thirsty":"nested"}',
        '{"a.thirsty":false}',
        "{}",
    ],
)
def test_snapshot_names_and_types_are_validated(invalid):
    with pytest.raises(ValueError):
        SourceSnapshot.from_json(invalid)


def test_initialize_does_not_replace_a_store_or_accept_shared_issuer(tmp_path):
    store, draft_key, review_key = make_store(tmp_path)
    with pytest.raises(SourceStoreDenied, match="already exists"):
        SourceStore.initialize(
            store.path,
            snapshot(9),
            POLICY,
            draft_key.public_only(),
            review_key.public_only(),
        )
    duplicate = replace(draft_key.public_only(), key_id="another-label")
    with pytest.raises(SourceStoreDenied, match="independent"):
        SourceStore.initialize(
            tmp_path / "other.sqlite3",
            snapshot(9),
            POLICY,
            draft_key.public_only(),
            duplicate,
        )
    assert store.head(include_source=True)["files"] == snapshot(1).files()

"""Durable operator approval for the exact signed JavaScript launch bytes."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

from tests.test_node_artifact_signature import _new_signer, _ok, _refused, _require_node
from utf.tarl import keystore
from utf.tarl.authority import AuthorityIssuer
from utf.thirsty_lang.artifact_signature import prepare_signature, publish_signature
from utf.thirsty_lang.release_channel import ReleaseChannel
from utf.thirsty_lang.shield import stdout_grant


@pytest.fixture
def deployment(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    private, public = _new_signer(tmp_path)
    store = tmp_path / "releases.sqlite3"
    policy = project / "stdout.tarl"
    policy.write_text(
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n',
        encoding="utf-8",
    )
    env = {**os.environ, "THIRSTY_SHIELD_STATE_DIR": str(tmp_path / "shield-state")}

    def run(*args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "utf.thirsty_lang.cli", *map(str, args)],
            cwd=project,
            env=env,
            capture_output=True,
            timeout=45,
        )

    def build(name, text):
        source = project / f"{name}.thirsty"
        source.write_text(text, encoding="utf-8")
        _ok(run("build", source, "--policy", policy, "--artifact-signing-key", private))
        return source.with_suffix(".js")

    return run, build, public, store, policy


def _digest(artifact: Path) -> str:
    return hashlib.sha256(artifact.read_bytes()).hexdigest()


def test_upgrade_rejects_old_signed_release_and_recovers_explicitly(deployment):
    _require_node()
    run, build, public, store, policy = deployment
    first = build("first", 'module first: governed\npour "first"\n')
    second = build("second", 'module second: governed\npour "second"\n')
    release = ["--release-store", store, "--release-channel", "stable"]
    operator = ["--channel", "stable"]
    state = json.loads(
        _ok(
            run("node-release", "init", store, *operator, "--artifact-key-file", public)
        )
    )
    assert state["generation"] == 0
    assert state["sha256"] is None

    def launch(artifact):
        return run(
            "run-js", artifact, "--policy", policy, "--authority", "operator", *release
        )

    def approve(artifact, previous, *options, reviewed=None):
        return run(
            "node-release",
            "approve",
            store,
            artifact,
            *operator,
            "--previous",
            previous,
            "--sha256",
            reviewed or _digest(artifact),
            *options,
        )

    _refused(launch(first), b"no active approval")
    _refused(approve(first, 0, reviewed=_digest(second)), b"reviewed SHA-256")
    assert json.loads(_ok(approve(first, 0)))["generation"] == 1
    assert _ok(launch(first)) == b"first\n"
    _refused(launch(second), b"not the active Node release")

    _refused(approve(second, 0), b"stale previous generation")
    assert json.loads(_ok(approve(second, 1)))["generation"] == 2
    assert _ok(launch(second)) == b"second\n"
    _refused(launch(first), b"not the active Node release")
    _ok(run("verify-js", first, "--artifact-key-file", public))
    _refused(run("verify-js", first, *release), b"not the active Node release")
    approved = json.loads(_ok(run("verify-js", second, *release)))
    assert (approved["generation"], approved["sha256"]) == (2, _digest(second))

    _refused(approve(first, 2), b"requires explicit restoration")
    restored = json.loads(_ok(approve(first, 2, "--restore", 1)))
    assert (restored["generation"], restored["restored_from"]) == (3, 1)
    assert _ok(launch(first)) == b"first\n"
    _refused(launch(second), b"not the active Node release")

    suspended = json.loads(
        _ok(run("node-release", "suspend", store, *operator, "--reason", "review"))
    )
    assert (suspended["generation"], suspended["operation"], suspended["reason"]) == (
        4,
        "suspend",
        "review",
    )
    _refused(launch(first), b"channel is suspended")
    _refused(launch(second), b"channel is suspended")
    _refused(run("verify-js", first, *release), b"channel is suspended")
    _refused(approve(first, 4), b"use explicit resume")
    resume = [
        "node-release",
        "resume",
        store,
        first,
        *operator,
        "--sha256",
        _digest(first),
    ]
    _refused(run(*resume, "--previous", 3), b"stale previous generation")
    active = json.loads(_ok(run(*resume, "--previous", 4)))
    assert (active["generation"], active["operation"], active["sha256"]) == (
        5,
        "resume",
        _digest(first),
    )
    assert _ok(launch(first)) == b"first\n"


def test_shield_release_gate_refuses_before_one_use_dispatch(deployment):
    _require_node()
    run, build, public, store, policy = deployment
    source = 'module status: governed\nshield {\n    pour "ready"\n}\n'
    artifact = build("status", source)
    release = ["--release-store", store, "--release-channel", "stable"]
    key = keystore.generate("shield-issuer", keystore.ROLE_AUTHORITY_ISSUER)
    key_file = public.with_name("issuer.pub.json")
    key.public_only().write(str(key_file))
    token = public.with_name("worker.claim.json")
    claim = AuthorityIssuer(key.key_id, key.private_bytes()).issue(
        "worker", [stdout_grant(source, (2, 1), "ready")], ttl_seconds=300
    )
    token.write_text(claim.to_json(), encoding="utf-8")
    _ok(
        run(
            "node-release",
            "init",
            store,
            "--channel",
            "stable",
            "--artifact-key-file",
            public,
        )
    )
    launch = [
        "run-js",
        artifact,
        "--policy",
        policy,
        "--authority-key-file",
        key_file,
        "--authority-token",
        token,
        *release,
    ]
    _refused(run(*launch), b"no active approval")
    assert not (store.parent / "shield-state").exists()
    _ok(
        run(
            "node-release",
            "approve",
            store,
            artifact,
            "--channel",
            "stable",
            "--previous",
            0,
            "--sha256",
            _digest(artifact),
        )
    )
    _ok(
        run("node-release", "suspend", store, "--channel", "stable", "--reason", "hold")
    )
    _refused(run(*launch), b"channel is suspended")
    assert not (store.parent / "shield-state").exists()
    _ok(
        run(
            "node-release",
            "resume",
            store,
            artifact,
            "--channel",
            "stable",
            "--previous",
            2,
            "--sha256",
            _digest(artifact),
        )
    )
    assert _ok(run(*launch)) == b"ready\n"
    repeated = run(*launch)
    assert (repeated.returncode, repeated.stdout) == (2, b"")
    assert b"already spent" in repeated.stderr


def test_selected_release_store_must_be_outside_launch_directory(deployment):
    run, build, public, _, policy = deployment
    artifact = build("script", 'module script: governed\npour "ready"\n')
    store = artifact.with_name("unprotected.sqlite3")
    _ok(
        run(
            "node-release",
            "init",
            store,
            "--channel",
            "stable",
            "--artifact-key-file",
            public,
        )
    )
    launch = ["run-js", artifact, "--policy", policy, "--authority", "operator"]
    _refused(
        run(*launch, "--release-store", store, "--release-channel", "stable"),
        b"outside the launch directory",
    )
    _refused(run(*launch, "--release-store", store), b"must be used together")


@pytest.fixture
def signed_channel(tmp_path):
    private, public = _new_signer(tmp_path)
    store = tmp_path / "releases.sqlite3"
    channel = ReleaseChannel.initialize(store, "stable", public)

    def sign(name):
        artifact = tmp_path / f"{name}.js"
        code = f"// {name} fixture\n".encode()
        artifact.write_bytes(code)
        publish_signature(artifact, prepare_signature(code, private))
        return artifact

    return channel, store, public, sign


def test_two_approvals_can_only_advance_a_generation_once(signed_channel):
    _, path, _, sign = signed_channel
    artifacts = [sign("first-candidate"), sign("second-candidate")]
    barrier = Barrier(len(artifacts))

    def operator(artifact):
        channel = ReleaseChannel(path, "stable")
        barrier.wait(timeout=10)
        try:
            return channel.approve(artifact, previous=0, sha256=_digest(artifact))
        except ValueError as exc:
            assert "stale previous generation" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(operator, artifacts))
    [winner] = [result for result in results if result is not None]
    assert winner.generation == 1
    assert ReleaseChannel(path, "stable").status() == winner


def test_failed_store_write_preserves_active_approval(signed_channel):
    channel, path, _, sign = signed_channel
    first, second = sign("first"), sign("second")
    current = channel.approve(first, previous=0, sha256=_digest(first))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TRIGGER io_failure BEFORE INSERT ON approvals "
            "BEGIN SELECT RAISE(ABORT, 'injected database fault'); END"
        )
    with pytest.raises(ValueError, match="I/O could not be confirmed"):
        channel.approve(second, previous=1, sha256=_digest(second))
    assert channel.verify(first) == current
    with pytest.raises(ValueError, match="not the active"):
        channel.verify(second)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER io_failure")
    assert channel.approve(second, previous=1, sha256=_digest(second)).generation == 2


def test_wrong_channel_and_wrong_restore_preserve_head(signed_channel):
    channel, path, public, sign = signed_channel
    first, second = sign("first"), sign("second")
    channel.approve(first, previous=0, sha256=_digest(first))
    current = channel.approve(second, previous=1, sha256=_digest(second))
    with pytest.raises(ValueError, match="selected channel"):
        ReleaseChannel(path, "beta").verify(second)
    with pytest.raises(ValueError, match="differs from the approved history"):
        third = sign("third")
        channel.approve(third, previous=2, sha256=_digest(third), restore=1)
    with pytest.raises(ValueError, match="already exists"):
        ReleaseChannel.initialize(path, "stable", public)
    assert channel.status() == current


@pytest.mark.parametrize("existing_approval", [False, True])
def test_suspend_during_upgrade_latches_until_explicit_recovery(
    signed_channel, existing_approval
):
    channel, path, _, sign = signed_channel
    first, second, recovery = sign("first"), sign("second"), sign("recovery")
    previous = 0
    if existing_approval:
        previous = channel.approve(first, previous=0, sha256=_digest(first)).generation
    barrier = Barrier(2)

    def approve_in_other_transaction():
        other = ReleaseChannel(path, "stable")
        barrier.wait(timeout=10)
        try:
            return other.approve(second, previous=previous, sha256=_digest(second))
        except ValueError as error:
            assert "stale previous generation" in str(error)
            return None

    with ThreadPoolExecutor(max_workers=1) as pool:
        upgrade = pool.submit(approve_in_other_transaction)
        barrier.wait(timeout=10)
        stop = channel.suspend(reason="operator review")
        advanced = upgrade.result()

    assert stop.operation == "suspend"
    assert stop.generation == (previous + (1 if advanced is None else 2))
    assert channel.suspend(reason="idempotent retry") == stop
    for artifact in (first, second, recovery):
        with pytest.raises(ValueError, match="channel is suspended"):
            channel.verify(artifact)

    with pytest.raises(ValueError, match="reviewed SHA-256"):
        channel.approve(
            recovery, previous=stop.generation, sha256=_digest(first), resume=True
        )
    approved = channel.approve(
        recovery, previous=stop.generation, sha256=_digest(recovery), resume=True
    )
    assert approved.generation == stop.generation + 1
    assert approved.operation == "resume"
    assert channel.verify(recovery) == approved


def test_suspending_empty_channel_blocks_initial_approval(signed_channel):
    channel, path, _, sign = signed_channel
    first = sign("first")
    stop = channel.suspend(previous=0, reason="Hold initial release")
    assert stop.generation == 1
    assert stop.sha256 is None
    reopened = ReleaseChannel(path, "stable")
    assert reopened.status() == stop
    with pytest.raises(ValueError, match="channel is suspended"):
        reopened.verify(first)
    with pytest.raises(ValueError, match="stale previous generation"):
        reopened.approve(first, previous=0, sha256=_digest(first))
    with pytest.raises(ValueError, match="use explicit resume"):
        reopened.approve(first, previous=1, sha256=_digest(first))
    active = reopened.approve(first, previous=1, sha256=_digest(first), resume=True)
    assert active.operation == "resume"
    assert active.generation == 2
    assert reopened.verify(first) == active


def test_v1_channel_reads_and_transactionally_migrates_on_suspend(signed_channel):
    _, path, _, sign = signed_channel
    first, second = sign("first"), sign("second")
    legacy = path.with_name("legacy.sqlite3")
    with closing(sqlite3.connect(path)) as db:
        metadata = db.execute("SELECT * FROM channel").fetchone()
    with closing(sqlite3.connect(legacy)) as db, db:
        db.executescript("""
            PRAGMA application_id = 0x54524C31;
            PRAGMA user_version = 1;
            CREATE TABLE channel (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                store_id TEXT NOT NULL, name TEXT NOT NULL,
                key_id TEXT NOT NULL, public_key BLOB NOT NULL
            );
            CREATE TABLE approvals (
                generation INTEGER PRIMARY KEY CHECK (generation > 0),
                sha256 TEXT NOT NULL,
                restored_from INTEGER REFERENCES approvals(generation),
                CHECK (restored_from IS NULL OR restored_from < generation)
            );
            CREATE INDEX approval_digest ON approvals (sha256);
            CREATE TRIGGER fail_suspend BEFORE INSERT ON approvals
            WHEN NEW.generation = 4 BEGIN SELECT RAISE(ABORT, 'stop failed'); END;
            """)
        db.execute("INSERT INTO channel VALUES (?, ?, ?, ?, ?)", metadata)
        db.executemany(
            "INSERT INTO approvals VALUES (?, ?, ?)",
            [
                (1, _digest(first), None),
                (2, _digest(second), None),
                (3, _digest(first), 1),
            ],
        )
    original = ReleaseChannel(legacy, "stable")
    restored = original.verify(first)
    assert (restored.generation, restored.restored_from, restored.operation) == (
        3,
        1,
        "restore",
    )
    with pytest.raises(ValueError, match="I/O could not be confirmed"):
        original.suspend(reason="review", previous=3)
    assert original.verify(first) == restored
    with closing(sqlite3.connect(legacy)) as db, db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        db.execute("DROP TRIGGER fail_suspend")
    assert original.suspend(reason="review", previous=3).generation == 4
    with closing(sqlite3.connect(legacy)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute(
            "SELECT operation, restored_from FROM approvals ORDER BY generation"
        ).fetchall() == [
            ("approve", None),
            ("approve", None),
            ("restore", 1),
            ("suspend", None),
        ]
    state = original.approve(
        second, previous=4, sha256=_digest(second), restore=2, resume=True
    )
    assert (state.generation, state.operation, state.restored_from) == (5, "resume", 2)
    assert original.verify(second) == state

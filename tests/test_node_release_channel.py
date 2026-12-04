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

"""Audited hosts bind admitted source imports and stop when evidence fails."""

import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.broker import CapabilityBroker
from utf.tarl.core import PolicyParser
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.runtime import TarlRuntime
from utf.tarl.source_import import SourceImportBinding
from utf.tarl.spec import TarlProof
from utf.tarl.verifier import ProofVerifier
from utf.thirsty_lang.package_manager import content_integrity

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, policy_file, write


@pytest.fixture
def project(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node is required for portable import audit verification")
    guest = tmp_path / "application"
    guest.mkdir()
    return guest


def test_audit_binds_transitive_source_and_exact_host_targets(tmp_path, project):
    leaf_text = 'pour "leaf executed"\n'
    bridge_text = 'import "mods/leaf.thirsty" as leaf\npour "bridge executed"\n'
    leaf = write(project / "mods/leaf.thirsty", leaf_text.replace("\n", "\r\n"))
    bridge = write(project / "bridge.thirsty", bridge_text.replace("\n", "\r"))
    main = write(
        project / "main.thirsty",
        'import "bridge.thirsty" as bridge\npour "entry executed"\n',
    )
    policy = policy_file(project, leaf, bridge)
    archive_path = tmp_path / "admission.sqlite3"
    launch(project, "build", main, "--policy", policy)
    for host, target in (("run", main), ("run-js", main.with_suffix(".js"))):
        launch(
            project,
            host,
            target,
            "--policy",
            policy,
            "--authority",
            "reader",
            "--audit-db",
            archive_path,
            "--require-audit",
            *(("--path-guard-root", project) if host == "run" else ()),
            output="leaf executed\nbridge executed\nentry executed\n",
        )
    expected = {
        SourceImportBinding.for_target(
            str(path.resolve()), content_integrity(text.encode("utf-8"))
        )
        for path, text in ((bridge, bridge_text), (leaf, leaf_text))
    }
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert archive.verify_chain().valid
        proofs = archive.query()
    for host in ("reference", "node"):
        imports = [
            proof
            for proof in proofs
            if proof.source_import is not None and proof.launch_binding.host == host
        ]
        assert len(imports) == len(expected)
        assert {proof.source_import for proof in imports} == expected
        assert all(proof.verdict.value == "ALLOW" for proof in imports)
    assert all(leaf_text.strip() not in p.to_json() for p in proofs)


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_failed_required_source_evidence_prevents_module_execution(
    tmp_path, project, host
):
    leaf = write(project / "side.thirsty", 'pour "guest effect must stay silent"\n')
    main = write(project / "main.thirsty", 'import "side.thirsty" as side\n')
    policy = policy_file(project, leaf)
    archive_path = tmp_path / (host + ".sqlite3")
    TarlAuditArchive(str(archive_path)).close()
    with closing(sqlite3.connect(archive_path)) as conn, conn:
        conn.execute("""
            CREATE TRIGGER refuse_source_evidence BEFORE INSERT ON proofs
            WHEN instr(NEW.proof_json, '"source_import"') > 0
            BEGIN SELECT RAISE(ABORT, 'simulated evidence write failure'); END
        """)
    if host == "run-js":
        launch(project, "build", main, "--policy", policy)
        main = main.with_suffix(".js")
    launch(
        project,
        host,
        main,
        "--policy",
        policy,
        "--authority",
        "reader",
        "--audit-db",
        archive_path,
        "--require-audit",
        output="",
        code=2,
        error="Governance denied",
    )
    with TarlAuditArchive(str(archive_path), create=False) as archive:
        assert all(proof.source_import is None for proof in archive.query())
        assert archive.verify_chain().valid


def test_signed_source_binding_keeps_policy_context_and_checks_expected_evidence():
    base = content_integrity(b"test")
    launch_binding = LaunchBinding.new("reference", base, entry=base)
    source = content_integrity(b"drink value = 2")
    expected = SourceImportBinding.for_target("module.thirsty", source)
    policy = 'when action == "import" => ALLOW'
    rt = TarlRuntime(PolicyParser.parse(policy), launch_binding=launch_binding)
    try:
        rt.set_signing_key("test", b"local proof test fixture")
        plain = CapabilityBroker(rt, authority="operator").require(
            "import", "module.thirsty"
        )
        observed = CapabilityBroker(
            rt, authority="operator", source_integrity=source
        ).require("import", "module.thirsty")
        assert plain.proof.context_hash == observed.proof.context_hash
        assert "source_import" not in plain.proof.to_dict()
        proof = TarlProof.from_json(observed.proof.to_json())
        assert proof.source_import == expected
        verifier = ProofVerifier().add_hmac_key("test", b"local proof test fixture")
        assert verifier.verify(
            proof,
            policy,
            expected_launch=launch_binding,
            expected_source_import=expected,
        ).valid
        other = SourceImportBinding.for_target("different.thirsty", source)
        mismatch = verifier.verify(proof, policy, expected_source_import=other)
        assert not mismatch.valid and mismatch.checks["signature"]
        assert not verifier.verify(replace(proof, source_import=other)).valid
        assert not verifier.verify(replace(proof, source_import=None)).valid
        with pytest.raises(ValueError, match="identify the import target"):
            rt.evaluate_with_proof(
                {"action": "import", "target": "module.thirsty"}, source_import=other
            )
    finally:
        rt.shutdown()


@pytest.mark.parametrize("integrity", [None, "invalid"])
def test_audited_node_requires_compiler_source_evidence(
    tmp_path, monkeypatch, integrity
):
    archive = tmp_path / "required.sqlite3"
    TarlAuditArchive(str(archive)).close()
    host = content_integrity(b"local fixture")
    binding = LaunchBinding.new("node", host, artifact=host)
    monkeypatch.setenv("THIRSTY_JS_SOURCE_ROOT", str(tmp_path))
    monkeypatch.setenv("THIRSTY_JS_AUDIT_DB", str(archive))
    monkeypatch.setenv("THIRSTY_JS_REQUIRE_AUDIT", "1")
    monkeypatch.setenv("THIRSTY_JS_LAUNCH_BINDING", json.dumps(binding.to_dict()))
    request = envelope('when action == "import" => ALLOW', operation="source-import")
    request["module"] = "side.thirsty"
    if integrity is not None:
        request["source_integrity"] = integrity
    status, stdout, stderr = exchange(request)
    assert (status, stdout) == (2, b"")
    assert "Governance denied" in stderr
    with TarlAuditArchive(str(archive), create=False) as audit:
        assert audit.count() == 0

"""Launch evidence survives serialization and participates in proof signatures."""

from contextlib import ExitStack
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.core import PolicyParser
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.runtime import TarlRuntime
from utf.tarl.schema import ContextSchema
from utf.tarl.spec import TarlProof
from utf.tarl.verifier import ProofVerifier
from utf.thirsty_lang.package_manager import content_integrity


def test_launch_binding_authenticates_and_prior_proofs_remain_readable(tmp_path):
    policy_source = "when true => ALLOW"
    host_digest = content_integrity(b"test host")
    entry = content_integrity(b"test source")
    launch = LaunchBinding.new("reference", host_digest, entry=entry)
    key = Ed25519PrivateKey.generate()
    verifier = ProofVerifier().add_ed25519_key("test", key.public_key())
    archive_path = tmp_path / "decisions.sqlite3"
    with ExitStack() as resources:
        archive = resources.enter_context(TarlAuditArchive(str(archive_path)))
        for expected in (None, launch):
            rt = TarlRuntime(PolicyParser.parse(policy_source), launch_binding=expected)
            resources.callback(rt.shutdown)
            rt.set_context_schema(ContextSchema()).set_ed25519_signing_key("test", key)
            rt.set_archive(archive)
            _, proof = rt.evaluate_with_proof({})
            roundtrip = TarlProof.from_json(proof.to_json())
            assert roundtrip.canonical_bytes() == proof.canonical_bytes()
            assert verifier.verify(
                roundtrip, policy_source, expected_launch=expected
            ).valid
            if expected is None:
                assert "launch_binding" not in proof.to_dict()
                assert not verifier.verify(
                    roundtrip, policy_source, expected_launch=launch
                ).valid
            else:
                wrong = replace(
                    launch, entry_integrity=content_integrity(b"other source")
                )
                mismatch = verifier.verify(
                    roundtrip, policy_source, expected_launch=wrong
                )
                assert not mismatch.valid and mismatch.checks["signature"]
                assert mismatch.checks["launch_binding"] is False
                assert not verifier.verify(
                    replace(roundtrip, launch_binding=wrong)
                ).valid
                assert not verifier.verify(
                    replace(roundtrip, launch_binding=None)
                ).valid

        assert archive.verify_chain().valid
        assert {row.launch_binding for row in archive.query()} == {None, launch}


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "thirsty.launch.v2"),
        ("host", "unknown"),
        ("run_id", "0"),
        ("runtime_integrity", None),
        ("entry_integrity", None),
        ("artifact_integrity", "sha256-" + "0" * 64),
        ("lock_integrity", "sha256-not-a-digest"),
    ],
)
def test_rejects_invalid_versioned_launch_binding(field, value):
    digest = content_integrity(b"test source")
    record = LaunchBinding.new("reference", digest, entry=digest).to_dict()
    record[field] = value
    with pytest.raises(ValueError, match="[Ll]aunch"):
        LaunchBinding.from_dict(record)

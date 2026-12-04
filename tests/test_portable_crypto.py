"""Exercise exact-octet crypto and TARL-governed entropy on both hosts."""

import hashlib
import hmac
import json
import re
import shutil
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.thirsty_lang import crypto_tools
from utf.thirsty_lang.js_crypto import COMPUTE, RANDOM_BYTES, UUID4
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

IMPORTS = 'when action == "import" and target in ["thirst::crypto", "thirst::fs", "thirst::collections"] => ALLOW\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"
READ_REPORT = (
    'when action == "read" and target == "thirst::fs.read_bytes:report.bin" => ALLOW\n'
)
SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
REPORT = b"\x00\xff\r\n"
HMAC_KEY = b"\xff\x00"


def prepare(root, host, source, rules):
    if host == "run-js" and shutil.which("node") is None:
        pytest.skip("Node is required for portable crypto verification")
    entry = write(
        root / "program.thirsty", 'import "thirst::crypto" as crypto\n' + source
    )
    policy = write(root / "program.tarl", rules + DENY)
    if host == "run-js":
        launch(root, "build", entry, "--policy", policy)
        entry = entry.with_suffix(".js")
    return host, entry, "--policy", policy, "--authority", "report-reviewer"


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_crypto_operations_on_exact_octets_with_separately_governed_file_read(
    tmp_path, host
):
    private_key = Ed25519PrivateKey.from_private_bytes(SEED)
    public = private_key.public_key().public_bytes_raw()
    signature = "ed25519:" + private_key.sign(REPORT).hex()
    mac = hmac.digest(HMAC_KEY, REPORT, "sha256").hex()
    digest = hashlib.sha256(REPORT).hexdigest()
    text = f"""import "thirst::fs" as fs
import "thirst::collections" as seq
glass verified(data: Bytes, proof: String, key: Bytes) -> Bool effects [] {{
    return crypto.ed25519_verify(data, proof, key)
}}
drink data = fs.read_bytes("report.bin")
drink private_seed = seq.bytes({list(SEED)})
drink key = seq.bytes({list(public)})
drink mac_key = seq.bytes({list(HMAC_KEY)})
pour crypto.sha256(data)
pour crypto.sha256("café 💧")
pour crypto.public_key(private_seed)
pour crypto.ed25519_sign(data, private_seed)
pour crypto.hmac(mac_key, data)
pour crypto.hmac_sha256(mac_key, data) == "{mac}"
pour crypto.verify_hmac(mac_key, data, "{mac}")
pour crypto.verify_hmac(mac_key, data, "💧")
pour verified(data, "{signature}", key)
pour crypto.verify(data[1:], "{signature}", "{public.hex()}")
pour crypto.verify(data, "ed25519:00", key)
pour crypto.verify(data, "{signature}", seq.bytes([1]))
"""
    (tmp_path / "report.bin").write_bytes(REPORT)
    launch(
        tmp_path,
        *prepare(tmp_path, host, text, IMPORTS + READ_REPORT + STDOUT),
        output="\n".join(
            [
                digest,
                hashlib.sha256("café 💧".encode()).hexdigest(),
                public.hex(),
                signature,
                mac,
                "True",
                "True",
                "False",
                "True",
                "False",
                "False",
                "False",
                "",
            ]
        ),
    )
    launch(
        tmp_path,
        *prepare(tmp_path, host, text, IMPORTS + STDOUT),
        code=2,
        output="",
        error="Governance denied",
    )


def read_grant(target):
    return f'when action == "read" and target == "{target}" => ALLOW\n'


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_entropy_targets_and_manifest_are_exact(tmp_path, host):
    read = read_grant("thirst::crypto.random_bytes:0")
    read += read_grant("thirst::crypto.random_bytes:3")
    read += read_grant("thirst::crypto.uuid4")
    text = 'pour crypto.random_bytes(0) == ""\npour crypto.random_bytes(3)\npour crypto.uuid4()\n'
    result = launch(tmp_path, *prepare(tmp_path, host, text, IMPORTS + STDOUT + read))
    empty, random, identifier = result.stdout.splitlines()
    assert empty == "True"
    assert re.fullmatch("[0-9a-f]{6}", random)
    parsed = UUID(identifier)
    assert parsed.version == 4 and str(parsed) == identifier
    if host == "run-js":
        manifest = json.loads(
            (tmp_path / "program.manifest.json").read_text(encoding="utf-8")
        )
        supported = manifest["build"]["supported_effects"]
        assert {
            "action": "read",
            "target_prefix": "thirst::crypto.random_bytes:",
        } in supported
        assert {"action": "read", "target": "thirst::crypto.uuid4"} in supported


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize(
    ("expression", "target"),
    [
        ("crypto.random_bytes(4)", "thirst::crypto.random_bytes:4"),
        ("crypto.uuid4()", "thirst::crypto.uuid4"),
    ],
)
def test_import_and_another_entropy_grant_do_not_authorize_the_read(
    tmp_path, host, expression, target
):
    args = prepare(
        tmp_path,
        host,
        f"pour {expression}\n",
        IMPORTS + STDOUT + read_grant("thirst::crypto.random_bytes:3"),
    )
    launch(tmp_path, *args, code=2, output="", error=target)


def test_node_entropy_requires_import_read_and_effect_bound_before_sampling():
    # A granted zero-length call can still be distinguished from denial by its reply.
    grant = read_grant("thirst::crypto.random_bytes:0")
    bound = [["read", "thirst::crypto.random_bytes:0"]]
    checks = [
        (grant + DENY, bound, 2, b""),
        (IMPORTS + DENY, bound, 2, b""),
        (IMPORTS + grant + DENY, [], 2, b""),
        (IMPORTS + grant + DENY, bound, 0, b'""'),
    ]
    for rules, effects, code, output in checks:
        request = {**envelope(rules, RANDOM_BYTES), "value": 0, "effects": effects}
        assert exchange(request, private_json=True)[:2] == (code, output)


@pytest.mark.parametrize("name", ["random_bytes", "uuid4", "__getattribute__"])
def test_compute_protocol_rejects_functions_outside_its_deterministic_inventory(name):
    request = {
        **envelope(IMPORTS + DENY, COMPUTE),
        "value": {"name": name, "args": []},
    }
    assert exchange(request, private_json=True)[:2] == (GUEST_OPERATION_FAILED, b"")
    assert exchange(request)[:2] == (1, b"")


def test_bounded_octet_inputs_and_strict_request_frames():
    maximum = crypto_tools.MAX_CRYPTO_BYTES
    full = b"\xff" * maximum
    assert crypto_tools.sha256(full) == hashlib.sha256(full).hexdigest()
    with pytest.raises(ValueError, match="1048576"):
        crypto_tools.sha256(full + b"\0")
    with pytest.raises(ValueError, match="1048576"):
        crypto_tools.sha256("é" * (maximum // 2 + 1))
    with pytest.raises(TypeError, match="immutable"):
        crypto_tools.sha256(bytearray(b"abc"))
    with pytest.raises(ValueError, match="nonempty"):
        crypto_tools.hmac_sha256(b"", full)

    private = envelope("when true => ALLOW", COMPUTE)
    value = {"name": "sha256", "args": [["bytes", "FF"]]}
    assert exchange({**private, "value": value}, private_json=True)[:2] == (
        GUEST_OPERATION_FAILED,
        b"",
    )
    random = {**envelope("when true => ALLOW", RANDOM_BYTES), "value": True}
    assert exchange(random, private_json=True)[:2] == (GUEST_OPERATION_FAILED, b"")
    uuid = {**envelope("when true => ALLOW", UUID4), "value": None}
    assert exchange(uuid, private_json=True)[:2] == (1, b"")

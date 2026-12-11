"""Portable HTTPS using a certificate-verified disposable loopback service."""

import shutil
import socket
from datetime import UTC, datetime, timedelta
from http.client import HTTPResponse
from io import BytesIO

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from utf.thirsty_lang import https_tools

from .test_js_source_modules import launch, write
from .test_package_fetch import certificate as certificate
from .test_package_fetch import mirror

TRUSTED_HOST = "thirsty-https.test"


@pytest.fixture
def dns_certificate(tmp_path, request):
    old_certificate, private_key = request.getfixturevalue("certificate")
    original = x509.load_pem_x509_certificate(old_certificate.read_bytes())
    key = serialization.load_pem_private_key(private_key.read_bytes(), password=None)
    assert isinstance(key, Ed25519PrivateKey)
    now = datetime.now(UTC)
    named = (
        x509.CertificateBuilder()
        .subject_name(original.subject)
        .issuer_name(original.issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(TRUSTED_HOST)]), critical=False
        )
        .sign(key, algorithm=None)
    )
    ca = tmp_path / "loopback-ca.pem"
    ca.write_bytes(named.public_bytes(serialization.Encoding.PEM))
    return ca, private_key


@pytest.mark.parametrize(
    "url,peer",
    [
        ("http://127.0.0.1/", "127.0.0.1"),
        ("https://127.0.0.1/", "127.0.0.2"),
        ("https://foo.test/", "bar.test"),
        ("https://foo.test/", "fe80::1%12"),
        ("https://foo.test/", "0.0.0.0"),
        ("https://foo.test/", "224.0.0.1"),
        ("https://foo.test/#fragment", "127.0.0.1"),
    ],
)
def test_https_rejects_invalid_endpoints(url, peer):
    with pytest.raises(ValueError):
        https_tools.prepare_get(url, peer)


def test_https_effect_freezes_peer_origin_and_target():
    request = https_tools.prepare_get(
        "HTTPS://FOO.TEST:00443/a/../%2f?q=%2b", "::ffff:192.0.2.10"
    )
    assert request.policy_target == (
        "thirst::https.get:https://foo.test/a/../%2f?q=%2b via 192.0.2.10"
    )
    assert request.request_target == "/a/../%2f?q=%2b"
    assert request.identity == "foo.test"
    assert request.authority == "foo.test"
    assert request.port == 443
    assert request.peer == "192.0.2.10"


def https_policy(*targets):
    return (
        'when action == "import" and target == "thirst::https" => ALLOW\n'
        + "".join(
            f'when action == "network" and target == "{t}" => ALLOW\n' for t in targets
        )
        + 'when action == "write" and target == "stdout" => ALLOW\n'
        + "when true => DENY\n"
    )


def test_both_hosts_pin_tls_identity_peer_and_redirects(
    tmp_path, dns_certificate, monkeypatch
):
    if shutil.which("node") is None:
        pytest.skip("Node is required for HTTPS host parity")
    ca, _key = dns_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    path = "/mirror/%2f?q=%2b"
    redirect_path = "/mirror/redirect"
    with mirror(
        dns_certificate, {path: (200, b"\xff\x00"), redirect_path: (302, b"moved")}
    ) as (origin, requests):
        base = origin.replace("127.0.0.1", TRUSTED_HOST).removesuffix("/mirror")
        good_url = base + path
        redirect_url = base + redirect_path
        wrong_name = base.replace(TRUSTED_HOST, "wrong.thirsty-https.test") + path
        targets = [
            f"thirst::https.get:{url} via 127.0.0.1"
            for url in (good_url, redirect_url, wrong_name)
        ]
        policy = write(tmp_path / "allow.tarl", https_policy(*targets))
        source = write(
            tmp_path / "retrieve.thirsty",
            f"""import "thirst::https" as https
drink response = https.get("{good_url}", "127.0.0.1")
pour response["status"]
drink body: Bytes = response["body"]
pour body[0]
drink redirected = https.get("{redirect_url}", "127.0.0.1")
pour redirected["status"]
spillage {{ https.get("{wrong_name}", "127.0.0.1") }}
error {{ pour "certificate rejected" }}
spillage {{ https.get("{good_url}", "127.0.0.1", 5000, 1) }}
error {{ pour "body rejected" }}
""",
        )
        launch(tmp_path, "build", source, "--policy", policy)
        for command, file in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                command,
                file,
                "--policy",
                policy,
                "--authority",
                "https-test",
                "--timeout-seconds",
                45,
                output="200\n255\n302\ncertificate rejected\nbody rejected\n",
            )
        assert requests == [path, redirect_path, path] * 2

        deny = write(
            tmp_path / "deny.tarl",
            https_policy(f"thirst::https.get:{good_url} via 127.0.0.2"),
        )
        launch(tmp_path, "build", source, "--policy", deny)
        for command, file in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                command,
                file,
                "--policy",
                deny,
                "--authority",
                "https-test",
                "--timeout-seconds",
                45,
                code=2,
                error="via 127.0.0.1",
                output="",
            )
        assert requests == [path, redirect_path, path] * 2


def test_https_chunk_reader_checks_bound_before_reading_content():
    stream = BytesIO(b"8\r\nabcdefgh\r\n0\r\n\r\n")
    with pytest.raises(ValueError, match="body limit"):
        https_tools._read_chunked(stream, 4)
    assert stream.tell() == len(b"8\r\n")


def test_https_chunk_reader_accepts_exact_bounds_extensions_and_trailers():
    stream = BytesIO(b"2;name=value\r\nab\r\n1\r\nc\r\n0\r\nTrace: ok\r\n\r\n")
    assert https_tools._read_chunked(stream, 3) == b"abc"


def test_https_response_extracts_chunked_body_without_framing_bytes():
    client, server = socket.socketpair()
    with client, server:
        server.sendall(
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"3\r\n\x00\xff\x01\r\n0\r\n\r\n"
        )
        server.shutdown(socket.SHUT_WR)
        with HTTPResponse(client) as response:
            response.begin()
            assert https_tools._read_response(response, 3) == (200, b"\x00\xff\x01")


@pytest.mark.parametrize(
    "framing", [b"not-hex\r\n", b"1\na\r\n", b"2\r\nx\r\n", b"0\r\n"]
)
def test_https_chunk_reader_fails_closed_on_invalid_framing(framing):
    with pytest.raises(ValueError):
        https_tools._read_chunked(BytesIO(framing), 8)

"""Signed source acquisition against a real local HTTPS mirror."""

import ssl
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Thread

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from .test_js_source_modules import launch, write
from .test_package_catalog import approve
from .test_package_publishers import signed_package_project


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    folder = tmp_path_factory.mktemp("https-publisher")
    key = Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Thirsty test mirror")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, algorithm=None)
    )
    certificate_path = folder / "mirror.pem"
    certificate_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private = folder / "mirror.key"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return certificate_path, private


@contextmanager
def mirror(certificate, responses):
    requested = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requested.append(self.path)
            status, data = responses.get(self.path, (404, b""))
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/mirror/beta/2.0.0/main.thirsty")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*certificate)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"https://127.0.0.1:{server.server_port}/mirror", requested
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def consumer(tmp_path):
    publisher = tmp_path / "publisher"
    catalog, entry, _ = signed_package_project(publisher)
    root = tmp_path / "consumer"
    write(
        root / "thirsty.toml", (publisher / "thirsty.toml").read_text(encoding="utf-8")
    )
    write(root / "vendor/catalog.toml", catalog.read_text(encoding="utf-8"))
    program = write(root / "src/main.thirsty", entry.read_text(encoding="utf-8"))
    responses = {
        name: (200, (publisher / "vendor" / name.removeprefix("/mirror/")).read_bytes())
        for name in (
            "/mirror/alpha/1.0.0/main.thirsty",
            "/mirror/beta/2.0.0/main.thirsty",
        )
    }
    return root, program, responses


def test_explicit_acquisition_runs_offline_on_both_hosts(consumer, certificate):
    root, entry, responses = consumer
    with mirror(certificate, responses) as (origin, requests):
        launch(
            root,
            "package-fetch",
            origin,
            "--ca-file",
            certificate[0],
            output="Fetched 2 package source files.\n",
        )
        assert requests == list(responses)
        launch(
            root,
            "package-fetch",
            origin,
            "--ca-file",
            certificate[0],
            output="Fetched 0 package source files.\n",
        )
        assert requests == list(responses)
        assert not (root / "thirsty.lock").exists()

    alpha = root / "vendor/alpha/1.0.0/main.thirsty"
    beta = root / "vendor/beta/2.0.0/main.thirsty"
    rules = approve(root, alpha, beta)
    launch(root, "lock")
    launch(
        root,
        "run",
        entry,
        "--locked",
        "--policy",
        rules,
        "--authority",
        "reader",
        output="Lockfile verified. Content integrity checks enabled.\n42\n",
    )
    launch(root, "build", entry, "--locked", "--policy", rules)
    launch(
        root,
        "run-js",
        entry.with_suffix(".js"),
        "--locked",
        "--policy",
        rules,
        "--authority",
        "reader",
        output="42\n",
    )


@pytest.mark.parametrize(
    "failure, message",
    [
        ((200, b"drink value = 0\n"), "Downloaded package source integrity"),
        ((302, b""), "Package mirror returned HTTP 302"),
    ],
)
def test_failed_transfer_publishes_no_sources(consumer, certificate, failure, message):
    root, _, responses = consumer
    beta = "/mirror/beta/2.0.0/main.thirsty"
    responses[beta] = failure
    with mirror(certificate, responses) as (origin, requests):
        launch(
            root,
            "package-fetch",
            origin,
            "--ca-file",
            certificate[0],
            code=1,
            error=message,
        )
        assert requests == list(responses)
    assert not (root / "vendor/alpha").exists()
    assert not (root / "vendor/beta").exists()
    assert not (root / "thirsty.lock").exists()


def test_existing_conflicting_file_is_preserved(consumer, certificate):
    root, _, responses = consumer
    existing = write(root / "vendor/beta/2.0.0/main.thirsty", "drink value = 7\n")
    with mirror(certificate, responses) as (origin, requests):
        launch(
            root,
            "package-fetch",
            origin,
            "--ca-file",
            certificate[0],
            code=1,
            error="Package source integrity check failed",
        )
        assert not requests
    assert existing.read_bytes() == b"drink value = 7\n"


def test_mirror_needs_a_trusted_tls_certificate(consumer, certificate):
    root, _, responses = consumer
    with mirror(certificate, responses) as (origin, requests):
        launch(root, "package-fetch", origin, code=1, error="CERTIFICATE_VERIFY_FAILED")
        assert not requests
    assert not (root / "vendor/alpha").exists()

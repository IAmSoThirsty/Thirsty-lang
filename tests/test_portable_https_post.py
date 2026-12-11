"""Authenticated POST checks with a disposable loopback receiver."""

import json
import shutil
import ssl
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from utf.thirsty_lang import https_tools, network_worker

from .test_js_source_modules import launch, write
from .test_package_fetch import certificate as certificate
from .test_portable_https import TRUSTED_HOST, https_policy
from .test_portable_https import dns_certificate as dns_certificate


@contextmanager
def receiver(certificate_files):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, self.headers["Content-Type"], body))
            data = b"confirmed"
            self.send_response(201)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*certificate_files)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://{TRUSTED_HOST}:{server.server_port}", received
        finally:
            server.shutdown()
            thread.join()


def test_post_preparation_binds_media_type_and_exact_immutable_bytes():
    request = https_tools.prepare_post(
        "HTTPS://Example.TEST:443/submit?q=%31",
        "192.0.2.1",
        b"\x00\xff",
        "Application/Vnd.Sample+JSON",
    )
    expected = sha256(b"\x00\xff").hexdigest()
    assert request.policy_target == (
        "thirst::https.post:https://example.test/submit?q=%31 via 192.0.2.1 "
        f"type application/vnd.sample+json sha256 {expected}"
    )
    assert request.body == b"\x00\xff"
    assert https_tools.prepare_get(
        "https://example.test/submit?q=%31", "192.0.2.1"
    ).policy_target == (
        "thirst::https.get:https://example.test/submit?q=%31 via 192.0.2.1"
    )
    assert (
        https_tools.prepare_post("https://example.test/", "192.0.2.1", b"").body == b""
    )


@pytest.mark.parametrize(
    "body,media",
    [
        (bytearray(b"mutable"), "text/plain"),
        (b"x" * (https_tools.MAX_UPLOAD_BYTES + 1), "application/octet-stream"),
        (b"data", "application/json; charset=utf-8"),
        (b"data", "text/plain\r\n"),
        (b"data", "\u0100/a"),
    ],
    ids=["mutable", "too-large", "parameters", "newline", "non-ascii"],
)
def test_post_rejects_invalid_body_and_media_before_dispatch(body, media):
    with pytest.raises(ValueError):
        https_tools.prepare_post("https://example.test/", "192.0.2.1", body, media)


def test_post_wire_body_requires_complete_hex_byte_pairs():
    assert https_tools.decode_upload("00ff") == b"\x00\xff"
    with pytest.raises(ValueError, match="Invalid HTTPS upload bytes"):
        https_tools.decode_upload("f")


def test_worker_reaps_reader_on_deadline_during_blocked_upload(tmp_path, monkeypatch):
    program = write(
        tmp_path / "blocked-worker.py", "from time import sleep\nsleep(15)\n"
    )
    launched = []
    original = network_worker.subprocess.Popen

    def observe(*args, **kwargs):
        child = original(*args, **kwargs)
        launched.append(child)
        return child

    monkeypatch.setattr(network_worker.subprocess, "Popen", observe)
    with pytest.raises(TimeoutError, match="Test upload timed out"):
        network_worker.run_worker(
            str(program),
            b"x" * (256 * 1024),
            label="Test upload",
            timeout_ms=1000,
            output_limit=64,
            checkpoint=None,
        )
    assert len(launched) == 1
    assert launched[0].poll() not in (0, None)


def test_post_reaches_authentic_peer_and_refuses_unapproved_content(
    tmp_path, request, monkeypatch
):
    test_certificate = request.getfixturevalue("dns_certificate")
    if shutil.which("node") is None:
        pytest.skip("Node is required for HTTPS POST host parity")
    ca, _key = test_certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    payload = "signed café payload " * 2400
    exact_bytes = payload.encode("utf-8")
    path = "/submit?q=%31"
    with receiver(test_certificate) as (origin, received):
        url = origin + path
        approved = https_tools.prepare_post(
            url, "127.0.0.1", exact_bytes, "application/json"
        )
        rules = https_policy(approved.policy_target).replace(
            'target == "thirst::https"',
            'target in ["thirst::https", "thirst::collections"]',
        )
        allow = write(tmp_path / "post.tarl", rules)
        source_text = f"""import "thirst::https" as https
import "thirst::collections" as collections
drink body: Bytes = collections.encode_utf8({json.dumps(payload, ensure_ascii=False)})
drink response = https.post("{url}", "127.0.0.1", body, "Application/JSON", 12000)
pour response["status"]
pour collections.decode_utf8(response["body"])
"""
        source = write(tmp_path / "submission.thirsty", source_text)
        launch(tmp_path, "build", source, "--policy", allow)
        for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                host,
                artifact,
                "--policy",
                allow,
                "--authority",
                "https-test",
                "--timeout-seconds",
                45,
                output="201\nconfirmed\n",
            )
        assert received == [(path, "application/json", exact_bytes)] * 2

        for name, variant in (
            ("changed-body", source_text.replace(payload, payload + "!")),
            ("changed-media", source_text.replace("Application/JSON", "text/plain")),
        ):
            changed = write(tmp_path / f"{name}.thirsty", variant)
            launch(tmp_path, "build", changed, "--policy", allow)
            for host, artifact in (
                ("run", changed),
                ("run-js", changed.with_suffix(".js")),
            ):
                launch(
                    tmp_path,
                    host,
                    artifact,
                    "--policy",
                    allow,
                    "--authority",
                    "https-test",
                    "--timeout-seconds",
                    45,
                    code=2,
                    error="thirst::https.post",
                    output="",
                )
        assert received == [(path, "application/json", exact_bytes)] * 2

        get_target = https_tools.prepare_get(url, "127.0.0.1").policy_target
        get_only = write(
            tmp_path / "get-only.tarl",
            rules.replace(approved.policy_target, get_target),
        )
        launch(tmp_path, "build", source, "--policy", get_only)
        for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                host,
                artifact,
                "--policy",
                get_only,
                "--authority",
                "https-test",
                "--timeout-seconds",
                45,
                code=2,
                error="thirst::https.post",
                output="",
            )
        assert received == [(path, "application/json", exact_bytes)] * 2

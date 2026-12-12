"""Exercise certificate-verified, pull-based HTTPS responses on both hosts."""

import json
import shutil
import ssl
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO, StringIO
from threading import Event, Thread
from time import monotonic_ns

import pytest

from utf.tarl.archive import TarlAuditArchive
from utf.thirsty_lang import https_stream
from utf.thirsty_lang.js_policy import _serve
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED

from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write
from .test_package_fetch import certificate as certificate
from .test_package_fetch import mirror
from .test_portable_https import TRUSTED_HOST, https_policy
from .test_portable_https import dns_certificate as dns_certificate

PEER = "127.0.0.1"
IMPORT = f'import "{https_stream.MODULE}" as net\n'
STREAM_IMPORT = f'when action == "import" and target == "{https_stream.MODULE}" => ALLOW\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def rules(*allowed):
    return STREAM_IMPORT + "".join(
        f'when action == "network" and target == "{target}" => ALLOW\n' for target in allowed
    ) + STDOUT + DENY


def run_hosts(root, program, policy, *, audit_dir=None, **expected):
    if not shutil.which("node"):
        pytest.skip("Node is required for HTTPS stream parity")
    source = write(root / "stream.thirsty", IMPORT + program)
    policy_file = write(root / "stream.tarl", policy)
    launch(root, "build", source, "--policy", policy_file)
    for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
        audit_options = (
            ("--audit-db", audit_dir / f"{host}.sqlite3", "--require-audit")
            if audit_dir is not None else ()
        )
        launch(
            root, host, artifact, "--policy", policy_file,
            "--authority", "stream-test", "--timeout-seconds", 45, *audit_options, **expected,
        )
    return source.with_suffix(".manifest.json")


@contextmanager
def held_body(certificate, *, prefix, length):
    started = Event()
    disconnected = Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.connection.settimeout(20)
            self.send_response(200)
            self.send_header("Content-Length", str(length))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(prefix)
                self.wfile.flush()
                started.set()
                if self.rfile.read(1) == b"":
                    disconnected.set()
            except (ConnectionResetError, BrokenPipeError, ssl.SSLEOFError):
                disconnected.set()

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer((PEER, 0), Handler) as srv:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(*certificate)
        srv.socket = tls.wrap_socket(srv.socket, server_side=True)
        serving = Thread(target=srv.serve_forever, daemon=True)
        serving.start()
        try:
            yield f"https://{TRUSTED_HOST}:{srv.server_port}/held", started, disconnected
        finally:
            srv.shutdown()
            serving.join()


def test_break_returns_first_chunk_while_peer_is_waiting_to_complete(
    tmp_path, dns_certificate, monkeypatch,
):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    with held_body(dns_certificate, prefix=b"\x00\xff", length=8) as (url, started, disconnected):
        request = https_stream.prepare(url, PEER, 15000, 8, 2)
        manifest_path = run_hosts(
            tmp_path / "guest",
            f'''drink lines: Unfold[Bytes] = net.get("{url}", "{PEER}", 15000, 8, 2)
for chunk in lines {{
    pour chunk[1]
    break
}}
''',
            rules(request.target),
            audit_dir=tmp_path, output="255\n",
        )
        assert started.is_set() and disconnected.wait(5)
        for host in ("run", "run-js"):
            with TarlAuditArchive(str(tmp_path / f"{host}.sqlite3"), create=False) as archive:
                assert archive.verify_chain().valid
                admitted = [proof for proof in archive.query(verdict="ALLOW")
                            if request.target in proof.matched_condition]
                # The request, the one pull, and that pull's delivery.
                assert len(admitted) == 3
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert {
            "action": "network", "target_prefix": https_stream.TARGET_PREFIX,
        } in manifest["build"]["supported_effects"]


def test_stream_construction_is_lazy_and_repeated_traversal_makes_new_requests(
    tmp_path, dns_certificate, monkeypatch,
):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    path = "/mirror/reports"
    with mirror(dns_certificate, {path: (200, b"abcde")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + path
        request = https_stream.prepare(url, PEER, 12000, 5, 2)
        description = f'drink chunks = net.get("{url}", "{PEER}", 12000, 5, 2)\n'
        run_hosts(tmp_path / "lazy", description + 'pour "constructed"\n', rules(), output="constructed\n")
        assert requests == []
        run_hosts(
            tmp_path / "repeat",
            description + """for chunk in chunks { pour length(chunk) }
for chunk in chunks { pour chunk[0] }
""",
            rules(request.target),
            output="2\n2\n1\n97\n99\n101\n",
        )
        assert requests == [path] * 4


def test_buffered_get_grant_cannot_open_stream_and_consumer_bound_applies(
    tmp_path, dns_certificate, monkeypatch,
):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    path = "/mirror/secret"
    with mirror(dns_certificate, {path: (200, b"protected")}) as (origin, requests):
        url = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror") + path
        prepared = https_stream.prepare(url, PEER, 12000, 32, 4)
        declaration = f'drink chunks = net.get("{url}", "{PEER}", 12000, 32, 4)\n'
        run_hosts(
            tmp_path / "wrong-grant",
            declaration + "for chunk in chunks { pour chunk }\n",
            STREAM_IMPORT + https_policy(prepared.request.policy_target),
            code=2, error=prepared.target, output="",
        )
        run_hosts(
            tmp_path / "consumer-bound",
            declaration + """glass consume(value: Unfold[Bytes]) effects [] {
    for item in value { break }
}
consume(chunks)
""",
            rules(prepared.target), code=2, error="effect outside declared bound", output="",
        )
        assert requests == []


def test_stream_rejects_oversized_and_non_success_response_before_body(
    tmp_path, dns_certificate, monkeypatch,
):
    monkeypatch.setenv("SSL_CERT_FILE", str(dns_certificate[0]))
    big, redirect = "/mirror/big", "/mirror/redirect"
    with mirror(
        dns_certificate, {big: (200, b"too large"), redirect: (302, b"redirected")},
    ) as (origin, requests):
        base = origin.replace(PEER, TRUSTED_HOST).removesuffix("/mirror")
        big_url, redirect_url = base + big, base + redirect
        allowed = [https_stream.prepare(url, PEER, 12000, 1, 1).target for url in (big_url, redirect_url)]
        run_hosts(
            tmp_path,
            f'''spillage {{
    for item in net.get("{big_url}", "{PEER}", 12000, 1, 1) {{ pour item }}
}} error {{ pour "oversize rejected" }}
spillage {{
    for item in net.get("{redirect_url}", "{PEER}", 12000, 32, 1) {{ pour item }}
}} error {{ pour "redirect rejected" }}
''',
            rules(*allowed), output="oversize rejected\nredirect rejected\n",
        )
        assert requests == [big, redirect] * 2


@pytest.mark.parametrize("op", https_stream.OPS)
def test_one_shot_broker_cannot_enter_a_stream_session(op):
    payload = envelope(rules(), op)
    if op == https_stream.OPEN_OP:
        payload.update(value="https://example.test/data", peer=PEER, timeout=15000, limit=8, chunk=2)
    else:
        payload.update(value="a" * 32)
    assert exchange(payload, private_json=True)[:2] == (1, b"")


def test_private_broker_rechecks_pull_and_cannot_redeem_another_subject(
    dns_certificate, monkeypatch,
):
    from utf.thirsty_lang import https_tools

    monkeypatch.setattr(https_tools, "_TRUST_FILE", str(dns_certificate[0]))
    with held_body(dns_certificate, prefix=b"ab", length=4) as (url, started, disconnected):
        request = https_stream.prepare(url, PEER, 12000, 4, 2)
        scope = https_stream.HttpsStreamScope()

        def wire(op, value, policy, subject="owner", **fields):
            payload = dict(envelope(policy, op), authority=subject, value=value, **fields)
            output, diagnostics = BytesIO(), StringIO()
            status = _serve(
                BytesIO(json.dumps(payload).encode("ascii")), output, diagnostics,
                private_json=True, private_session=True, streams=scope,
            )
            return status, output.getvalue()

        try:
            full = rules(request.target)
            status, token = wire(
                https_stream.OPEN_OP, url, full, peer=PEER, timeout=12000, limit=4, chunk=2,
            )
            assert status == 0
            ticket = json.loads(token)
            assert started.wait(5)
            assert wire(https_stream.CLOSE_OP, ticket, full, subject="different") == (0, b"true")
            assert wire(https_stream.PULL_OP, ticket, full, subject="different") == (
                GUEST_OPERATION_FAILED, b"",
            )
            assert wire(https_stream.PULL_OP, ticket, full) == (0, b'"6162"')
            assert wire(https_stream.PULL_OP, ticket, rules()) == (2, b"")
            assert wire(https_stream.CLOSE_OP, ticket, rules()) == (0, b"true")
            assert disconnected.wait(5)
        finally:
            scope.close()


def test_worker_deadline_releases_an_idle_connection(dns_certificate, monkeypatch):
    from utf.thirsty_lang import https_tools

    monkeypatch.setattr(https_tools, "_TRUST_FILE", str(dns_certificate[0]))
    with held_body(dns_certificate, prefix=b"a", length=4) as (url, started, disconnected):
        scope = https_stream.HttpsStreamScope()
        try:
            request = https_stream.prepare(url, PEER, 5_000, 4, 1)
            ticket = scope.open(request, lambda: None)
            assert started.wait(1)
            assert scope.pull(ticket, lambda: None) == b"a"
            assert disconnected.wait(8), "idle worker must close before the next pull"
            with pytest.raises(TimeoutError, match="timed out"):
                scope.pull(ticket, lambda: None)
            with pytest.raises(ValueError, match="not active"):
                scope.target(ticket)
        finally:
            scope.close()


def test_stream_cannot_disclose_a_chunk_after_deadline_in_delivery_check(
    dns_certificate, monkeypatch,
):
    from utf.thirsty_lang import https_tools

    monkeypatch.setattr(https_tools, "_TRUST_FILE", str(dns_certificate[0]))
    now = monotonic_ns()
    clock = [now]
    monkeypatch.setattr(https_stream, "monotonic_ns", lambda: clock[0])
    with held_body(dns_certificate, prefix=b"a", length=2) as (url, _started, disconnected):
        scope = https_stream.HttpsStreamScope()

        def authorize(candidate):
            assert candidate == b"a"
            clock[0] = now + 13_000_000_000

        try:
            request = https_stream.prepare(url, PEER, 12_000, 2, 1)
            ticket = scope.open(request, lambda: None)
            with pytest.raises(TimeoutError, match="timed out"):
                scope.pull(ticket, lambda: None, authorize_delivery=authorize)
            assert disconnected.wait(5)
            with pytest.raises(ValueError, match="not active"):
                scope.target(ticket)
        finally:
            scope.close()


def test_chunk_decoder_yields_subchunks_without_consuming_an_oversize_next_chunk():
    from utf.thirsty_lang.https_tools import _chunked_parts

    response = BytesIO(b"4;name=value\r\nabcd\r\n3\r\nbad\r\n0\r\n\r\n")
    chunks = _chunked_parts(response, 6, 2)
    assert next(chunks) == b"ab"
    assert next(chunks) == b"cd"
    with pytest.raises(ValueError, match="body limit"):
        next(chunks)
    assert response.read() == b"bad\r\n0\r\n\r\n"

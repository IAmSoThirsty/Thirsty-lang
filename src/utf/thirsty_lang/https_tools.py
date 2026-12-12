"""Governed HTTPS requests to one named origin and one admitted numeric peer."""

from __future__ import annotations

import json
import os
import re
import socket
import ssl
import sys
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPConnection, HTTPException, HTTPResponse
from ipaddress import IPv4Address, IPv6Address, ip_address
from struct import Struct
from threading import Timer
from time import monotonic_ns
from typing import IO

MODULE = "thirst::https"
GET_OP = "https-get"
POST_OP = "https-post"
TARGET_PREFIX = f"{MODULE}.get:"
POST_TARGET_PREFIX = f"{MODULE}.post:"
DEFAULT_TIMEOUT_MS = 5000
MAX_TIMEOUT_MS = 15000
MAX_BODY_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 1024 * 1024
MAX_STREAM_CHUNK_BYTES = 64 * 1024
STREAM_HEADER = Struct(">BI")
STREAM_EOF, STREAM_DATA, STREAM_ERROR = 0, 1, 2
STREAM_ERROR_LIMIT = 160
DEFAULT_MEDIA_TYPE = "application/octet-stream"
_WORKER_INPUT_LIMIT = MAX_UPLOAD_BYTES * 2 + 16_384
_MEDIA_TYPE = re.compile(r"[A-Za-z0-9!#$%&'*+.^_|~-]+/[A-Za-z0-9!#$%&'*+.^_|~-]+")
_MAX_HEADER_BYTES = 64 * 1024
_MAX_CHUNK_LINE = 8192
_CHUNK_SIZE = re.compile(rb"([0-9A-Fa-f]{1,16})(?:[ \t]*;[\t -~]*)?")
_HEX = re.compile(r"[0-9a-f]*")
_TRUST_FILE = os.environ.get("SSL_CERT_FILE")
if _TRUST_FILE:
    _TRUST_FILE = os.path.abspath(_TRUST_FILE)

Address = IPv4Address | IPv6Address
WorkerArguments = tuple[str, str | None, str | None, str, int, str, str, str, int, str | None]


def _peer(value: object) -> Address:
    if type(value) is not str or len(value) > 45 or "%" in value:
        raise ValueError("Expected an unscoped numeric HTTPS peer")
    try:
        ip = ip_address(value)
    except ValueError:
        raise ValueError("Expected an unscoped numeric HTTPS peer") from None
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_unspecified
        or ip.is_multicast
        or (isinstance(ip, IPv6Address) and ip.is_link_local)
        or ip == IPv4Address("255.255.255.255")
    ):
        raise ValueError("Expected a unicast HTTPS peer with an unambiguous address")
    return ip


@dataclass(frozen=True)
class HttpsRequest:
    method: str
    body: bytes | None
    media_type: str | None
    policy_target: str
    identity: str
    authority: str
    request_target: str
    peer: str
    port: int
    timeout_ms: int
    max_bytes: int


def prepare_get(
    url: object,
    peer: object,
    timeout_ms: object = DEFAULT_TIMEOUT_MS,
    max_bytes: object = MAX_BODY_BYTES,
) -> HttpsRequest:
    """Freeze a GET target without changing its existing policy spelling."""
    return _prepare_request("GET", url, peer, timeout_ms, max_bytes)


def _checked_media_type(value: object) -> str:
    if (
        type(value) is not str
        or len(value) > 127
        or _MEDIA_TYPE.fullmatch(value) is None
    ):
        raise ValueError("Expected a bounded HTTPS media type without parameters")
    return value.lower()


def decode_upload(value: object) -> bytes:
    if (
        type(value) is not str
        or len(value) > MAX_UPLOAD_BYTES * 2
        or len(value) % 2
        or _HEX.fullmatch(value) is None
    ):
        raise ValueError("Invalid HTTPS upload bytes")
    return bytes.fromhex(value)


def prepare_post(
    url: object,
    peer: object,
    body: object,
    media_type: object = DEFAULT_MEDIA_TYPE,
    timeout_ms: object = DEFAULT_TIMEOUT_MS,
    max_bytes: object = MAX_BODY_BYTES,
) -> HttpsRequest:
    """Bind immutable request bytes and the media type to the POST authorization."""
    if type(body) is not bytes or len(body) > MAX_UPLOAD_BYTES:
        raise ValueError(
            f"HTTPS POST requires Bytes of at most {MAX_UPLOAD_BYTES} bytes"
        )
    return _prepare_request(
        "POST",
        url,
        peer,
        timeout_ms,
        max_bytes,
        body=body,
        media_type=_checked_media_type(media_type),
    )


def _prepare_request(
    method: str,
    url: object,
    peer: object,
    timeout_ms: object,
    max_bytes: object,
    *,
    body: bytes | None = None,
    media_type: str | None = None,
) -> HttpsRequest:
    from utf.thirsty_lang.effect_bounds import MAX_TARGET_BYTES
    from utf.thirsty_lang.url_tools import parse_http

    if type(timeout_ms) is not int or not 1 <= timeout_ms <= MAX_TIMEOUT_MS:
        raise ValueError(
            f"HTTPS timeout must be an Int from 1 to {MAX_TIMEOUT_MS} milliseconds"
        )
    if type(max_bytes) is not int or not 0 <= max_bytes <= MAX_BODY_BYTES:
        raise ValueError(f"HTTPS body limit must be an Int from 0 to {MAX_BODY_BYTES}")
    endpoint = parse_http(url)
    if endpoint["scheme"] != "https":
        raise ValueError("Expected an absolute HTTPS URL")
    host, origin, target, port = (
        endpoint["host"],
        endpoint["origin"],
        endpoint["request_target"],
        endpoint["port"],
    )
    assert isinstance(host, str) and isinstance(origin, str) and isinstance(target, str)
    assert type(port) is int
    selected = _peer(peer)
    if endpoint["host_kind"] != "dns" and _peer(host) != selected:
        raise ValueError("An IP-literal HTTPS URL requires the same numeric peer")
    address = str(selected)
    effect = f"{MODULE}.{method.lower()}:{origin}{target} via {address}"
    if body is not None:
        effect += f" type {media_type} sha256 {sha256(body).hexdigest()}"
    if len(effect) > MAX_TARGET_BYTES:
        raise ValueError("HTTPS authorization target is too long")
    return HttpsRequest(
        method,
        body,
        media_type,
        effect,
        host.removesuffix("."),
        origin.removeprefix("https://"),
        target,
        address,
        port,
        timeout_ms,
        max_bytes,
    )


def _crlf_line(stream: IO[bytes], limit: int) -> bytes:
    line = stream.readline(limit + 1)
    if len(line) > limit or not line.endswith(b"\r\n"):
        raise ValueError("Invalid HTTPS chunk framing")
    return line[:-2]


def _chunked_parts(stream: IO[bytes], limit: int, chunk_bytes: int) -> Iterator[bytes]:
    while True:
        size_match = _CHUNK_SIZE.fullmatch(_crlf_line(stream, _MAX_CHUNK_LINE))
        if size_match is None:
            raise ValueError("Invalid HTTPS chunk size")
        size = int(size_match[1], 16)
        if size > limit:
            raise ValueError("HTTPS response exceeds the body limit")
        if size == 0:
            break
        limit -= size
        while size:
            count = min(size, chunk_bytes)
            data = stream.read(count)
            if len(data) != count:
                raise ValueError("Incomplete or invalid HTTPS chunk")
            size -= count
            if size == 0 and stream.read(2) != b"\r\n":
                raise ValueError("Incomplete or invalid HTTPS chunk")
            yield data

    remaining = _MAX_HEADER_BYTES
    while trailer := _crlf_line(stream, remaining):
        remaining -= len(trailer) + 2


def _read_chunked(stream: IO[bytes], limit: int) -> bytes:
    body = bytearray()
    for part in _chunked_parts(stream, limit, MAX_STREAM_CHUNK_BYTES):
        body.extend(part)
    return bytes(body)


def _response_framing(response: HTTPResponse, limit: int) -> tuple[bool, int | None]:
    if not 200 <= response.status <= 599:
        raise ValueError("Unsupported HTTPS response status")
    headers = response.getheaders()
    if sum(len(key) + len(value) + 4 for key, value in headers) > _MAX_HEADER_BYTES:
        raise ValueError("HTTPS response headers exceed the limit")
    lengths = response.headers.get_all("Content-Length", [])
    transfers = response.headers.get_all("Transfer-Encoding", [])
    if (
        len(lengths) > 1
        or (lengths and transfers)
        or (transfers and (len(transfers) != 1 or transfers[0].lower() != "chunked"))
    ):
        raise ValueError("Ambiguous or unsupported HTTPS response framing")
    if lengths and not re.fullmatch(r"[0-9]{1,19}", lengths[0].strip()):
        raise ValueError("Invalid HTTPS Content-Length")
    if response.status == 204 and (lengths or transfers):
        raise ValueError("Unexpected framing for an HTTPS 204 response")
    if response.status in (204, 304):
        return False, 0
    if transfers:
        if response.fp is None:
            raise ValueError("Missing HTTPS response stream")
        return True, None
    expected = response.length
    if expected is not None and expected > limit:
        raise ValueError("HTTPS response exceeds the body limit")
    return False, expected


def _read_response(response: HTTPResponse, max_bytes: int) -> tuple[int, bytes]:
    chunked, expected = _response_framing(response, max_bytes)
    if chunked:
        assert response.fp is not None
        return response.status, _read_chunked(response.fp, max_bytes)
    if response.status in (204, 304):
        return response.status, b""
    body = response.read(max_bytes + 1)
    if len(body) > max_bytes or (expected is not None and len(body) != expected):
        raise ValueError("Oversized or incomplete HTTPS response body")
    return response.status, body


def _response_parts(
    response: HTTPResponse,
    chunked: bool,
    expected: int | None,
    limit: int,
    chunk_bytes: int,
) -> Iterator[bytes]:
    if chunked:
        assert response.fp is not None
        yield from _chunked_parts(response.fp, limit, chunk_bytes)
        return
    if expected is not None:
        while expected:
            count = min(expected, chunk_bytes)
            data = response.read(count)
            if len(data) != count:
                raise ValueError("Incomplete HTTPS stream body")
            expected -= count
            yield data
        return
    while limit:
        data = response.read(min(limit, chunk_bytes))
        if not data:
            return
        limit -= len(data)
        yield data
    if response.read(1):
        raise ValueError("HTTPS response exceeds the body limit")


@contextmanager
def _worker_connection(
    method: str,
    body_hex: str | None,
    media_type: str | None,
    peer: str,
    port: int,
    identity: str,
    authority: str,
    target: str,
    timeout_ms: int,
    trust_file: str | None,
) -> Iterator[HTTPResponse]:
    if method == "GET" and body_hex is None and media_type is None:
        body = None
    elif method == "POST":
        body = decode_upload(body_hex)
        media_type = _checked_media_type(media_type)
    else:
        raise ValueError("Invalid HTTPS worker method or body")
    headers = {"Host": authority, "Connection": "close", "Accept-Encoding": "identity"}
    if media_type is not None:
        headers["Content-Type"] = media_type
    address = _peer(peer)
    family = socket.AF_INET if isinstance(address, IPv4Address) else socket.AF_INET6
    context = ssl.create_default_context(cafile=trust_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.hostname_checks_common_name = False
    with socket.socket(family, socket.SOCK_STREAM) as transport:
        transport.settimeout(timeout_ms / 1000)
        transport.connect((str(address), port))
        with context.wrap_socket(
            transport, server_hostname=identity, suppress_ragged_eofs=False
        ) as secured:
            with closing(HTTPConnection(identity, port)) as connection:
                connection.sock = secured
                connection.request(method, target, body=body, headers=headers)
                with connection.getresponse() as response:
                    yield response


def worker_arguments(request: HttpsRequest) -> WorkerArguments:
    return (
        request.method,
        request.body.hex() if request.body is not None else None,
        request.media_type,
        request.peer,
        request.port,
        request.identity,
        request.authority,
        request.request_target,
        request.timeout_ms,
        _TRUST_FILE,
    )


def _write_stream_frame(pipe: IO[bytes], kind: int, payload: bytes = b"") -> None:
    pipe.write(STREAM_HEADER.pack(kind, len(payload)))
    pipe.write(payload)
    pipe.flush()


def _stream_worker(
    request: WorkerArguments, limit: int, chunk_bytes: int, deadline_ns: int,
) -> None:
    if (
        request[0] != "GET"
        or type(limit) is not int or not 0 <= limit <= MAX_BODY_BYTES
        or type(chunk_bytes) is not int or not 1 <= chunk_bytes <= MAX_STREAM_CHUNK_BYTES
        or type(deadline_ns) is not int
    ):
        raise ValueError("Invalid HTTPS stream request")
    lifetime = (deadline_ns - monotonic_ns()) / 1_000_000_000
    if not 0 < lifetime <= MAX_TIMEOUT_MS / 1000:
        raise ValueError("HTTPS stream deadline exceeded")
    # An idle worker must release its socket even if the parent cannot send close.
    expiry = Timer(lifetime, os._exit, args=(3,))
    expiry.daemon = True
    expiry.start()
    try:
        with _worker_connection(*request) as response:
            chunked, expected = _response_framing(response, limit)
            if response.status >= 300:
                raise ValueError(f"HTTPS stream received status {response.status}")
            parts = _response_parts(response, chunked, expected, limit, chunk_bytes)
            output = sys.stdout.buffer
            _write_stream_frame(output, STREAM_DATA)
            while sys.stdin.buffer.read(1) == b"\x01":
                payload = next(parts, None)
                if payload is None:
                    _write_stream_frame(output, STREAM_EOF)
                    return
                _write_stream_frame(output, STREAM_DATA, payload)
    finally:
        expiry.cancel()


def dispatch_prepared(
    request: HttpsRequest,
    *,
    checkpoint: Callable[[], None] | None = None,
) -> dict[str, int | bytes]:
    """Dispatch a request whose exact policy target the caller has admitted."""
    from utf.thirsty_lang.network_worker import run_worker

    payload = json.dumps(
        (worker_arguments(request), request.max_bytes),
        ensure_ascii=True,
    ).encode("ascii")
    wire = run_worker(
        __file__,
        payload,
        label="HTTPS request",
        timeout_ms=request.timeout_ms,
        output_limit=request.max_bytes * 2 + 64,
        checkpoint=checkpoint,
    )
    response = json.loads(wire)
    if (
        type(response) is not list
        or len(response) != 2
        or type(response[0]) is not int
        or not 200 <= response[0] <= 599
        or type(response[1]) is not str
        or len(response[1]) > request.max_bytes * 2
        or len(response[1]) % 2
        or _HEX.fullmatch(response[1]) is None
    ):
        raise ValueError("Invalid HTTPS worker response")
    return {"status": response[0], "body": bytes.fromhex(response[1])}


def response_body_size(response: dict[str, int | bytes]) -> int:
    body = response["body"]
    assert isinstance(body, bytes)
    return len(body)


def get(
    url: str,
    peer: str,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    max_bytes: int = MAX_BODY_BYTES,
) -> dict[str, int | bytes]:
    return dispatch_prepared(prepare_get(url, peer, timeout_ms, max_bytes))


def post(
    url: str,
    peer: str,
    body: bytes,
    media_type: str = DEFAULT_MEDIA_TYPE,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    max_bytes: int = MAX_BODY_BYTES,
) -> dict[str, int | bytes]:
    return dispatch_prepared(
        prepare_post(url, peer, body, media_type, timeout_ms, max_bytes)
    )


def exports() -> dict:
    return {"get": get, "post": post}


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit(2)
    mode = sys.stdin.buffer.read(1)
    if mode == b"\x02":
        raw = sys.stdin.buffer.readline(_WORKER_INPUT_LIMIT + 1)
        if not raw.endswith(b"\n") or len(raw) > _WORKER_INPUT_LIMIT:
            raise SystemExit(2)
        try:
            _stream_worker(*json.loads(raw))
        except (OSError, ValueError, TypeError, HTTPException) as error:
            message = str(error) if isinstance(error, ValueError) else "HTTPS stream failed"
            # Keep worker replies ASCII and bounded even on a backend error.
            with suppress(OSError):
                _write_stream_frame(
                    sys.stdout.buffer, STREAM_ERROR, message.encode("ascii", "replace")[:STREAM_ERROR_LIMIT],
                )
            raise SystemExit(1) from None
        raise SystemExit(0)
    if mode != b"\x01":
        raise SystemExit(2)
    raw = sys.stdin.buffer.read(_WORKER_INPUT_LIMIT + 1)
    if len(raw) > _WORKER_INPUT_LIMIT:
        raise SystemExit(2)
    try:
        arguments, limit = json.loads(raw)
        with _worker_connection(*arguments) as response:
            status, body = _read_response(response, limit)
    except (OSError, ValueError, TypeError, HTTPException):
        raise SystemExit(1) from None
    print(json.dumps([status, body.hex()]), flush=True)

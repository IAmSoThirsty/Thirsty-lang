"""Explicit transport for source releases selected from a signed local catalog."""

from __future__ import annotations

import re
import ssl
import time
import tomllib
from contextlib import closing, suppress
from http.client import HTTPResponse, HTTPSConnection
from pathlib import Path
from socket import SHUT_RDWR
from threading import Timer
from urllib.parse import quote, urlsplit

from utf.thirsty_lang.file_output import (
    create_canonical_directories,
    missing_directories,
    output_parts,
    write_bytes_atomic,
)
from utf.thirsty_lang.js_input import read_file_bytes
from utf.thirsty_lang.package_catalog import (
    MAX_PACKAGE_SOURCE,
    Release,
    catalog_path,
    publisher_keys,
    read_package_source,
    registry_dependencies,
    resolve_catalog,
)
from utf.thirsty_lang.package_manager import content_integrity

_MANIFEST = ("thirsty.toml",)
_MANIFEST_LIMIT = 512 * 1024
_MIRROR_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_FETCH_SECONDS = 120.0
_SOCKET_SECONDS = 15.0


def _mirror(origin: str) -> tuple[str, int, str]:
    if not 1 <= len(origin) <= 2048 or any(not 33 <= ord(ch) <= 126 for ch in origin):
        raise ValueError("Expected an ASCII HTTPS package mirror URL")
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or {"@", "%"} & set(parsed.netloc)
        or {"?", "#"} & set(origin)
    ):
        raise ValueError(
            "Package mirrors must use HTTPS without credentials, query, or fragment"
        )
    prefix = parsed.path.removesuffix("/")
    if prefix and any(
        part in {".", ".."} or _MIRROR_SEGMENT.fullmatch(part) is None
        for part in prefix[1:].split("/")
    ):
        raise ValueError("Package mirror prefix must contain plain path segments")
    port = parsed.port
    if port == 0:
        raise ValueError("Package mirror port must be positive")
    return parsed.hostname, port or 443, prefix


def _time_left(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Package acquisition deadline exceeded")
    return min(remaining, _SOCKET_SECONDS)


def _read_source(response: HTTPResponse, path: str, deadline: float) -> bytes:
    if response.status != 200:
        raise ValueError(f"Package mirror returned HTTP {response.status} for {path}")
    encodings = [
        v.strip().lower() for v in response.headers.get_all("Content-Encoding", [])
    ]
    transfers = [
        v.strip().lower() for v in response.headers.get_all("Transfer-Encoding", [])
    ]
    lengths = response.headers.get_all("Content-Length", [])
    if encodings not in ([], ["identity"]):
        raise ValueError("Package mirror must serve uncompressed source bytes")
    if transfers and (transfers != ["chunked"] or lengths):
        raise ValueError("Unsupported package response framing")
    size = None
    if lengths:
        if len(lengths) != 1 or re.fullmatch(r"[0-9]{1,10}", lengths[0]) is None:
            raise ValueError("Invalid package response content length")
        size = int(lengths[0])
        if size > MAX_PACKAGE_SOURCE:
            raise ValueError("Package source exceeds its byte limit")
    data = bytearray()
    while True:
        _time_left(deadline)
        chunk = response.read1(min(65536, MAX_PACKAGE_SOURCE + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_PACKAGE_SOURCE:
            raise ValueError("Package source exceeds its byte limit")
    if size is not None and len(data) != size:
        raise ValueError("Package mirror sent an incomplete source")
    return bytes(data)


def _download(
    host: str,
    port: int,
    path: str,
    tls: ssl.SSLContext,
    deadline: float,
) -> bytes:
    with closing(
        HTTPSConnection(host, port, timeout=_time_left(deadline), context=tls)
    ) as connection:
        connection.connect()
        stream = connection.sock
        if stream is None:
            raise OSError("Package mirror connection did not open a socket")

        def interrupt() -> None:
            with suppress(OSError):
                stream.shutdown(SHUT_RDWR)

        timer = Timer(_time_left(deadline), interrupt)
        timer.daemon = True
        timer.start()
        try:
            connection.request("GET", path, headers={"Accept-Encoding": "identity"})
            with connection.getresponse() as response:
                return _read_source(response, path, deadline)
        finally:
            timer.cancel()


def fetch_packages(root: Path, origin: str, ca_file: Path | None = None) -> int:
    """Acquire only digest-matching sources authorized by the project's publisher pins."""
    root = root.resolve(strict=True)
    host, port, prefix = _mirror(origin)
    manifest_bytes = read_file_bytes(_MANIFEST, _MANIFEST_LIMIT, root=root)
    manifest = tomllib.loads(manifest_bytes.decode("utf-8"))
    registry = catalog_path(manifest)
    if registry is None:
        raise ValueError("Package acquisition requires a local signed catalog")
    keys = publisher_keys(manifest)
    if keys is None:
        raise ValueError("Package acquisition requires registry.trust publisher pins")
    dependencies = manifest.get("dependencies", {})
    if not isinstance(dependencies, dict):
        raise ValueError("Manifest dependencies must be a table")
    direct = registry_dependencies(dependencies)
    if not direct:
        raise ValueError("No registry package dependencies to acquire")
    catalog, identity = resolve_catalog(root, registry, direct, keys)

    missing: list[Release] = []
    for release in catalog.selected.values():
        output_parts("/".join(release.path))
        try:
            read_package_source(root, release)
        except FileNotFoundError:
            missing_directories(str(root.joinpath(*release.path).parent))
            missing.append(release)
    if not missing:
        return 0

    tls = ssl.create_default_context(
        cafile=str(ca_file) if ca_file is not None else None
    )
    deadline = time.monotonic() + _FETCH_SECONDS
    staged: list[tuple[Release, bytes]] = []
    for release in missing:
        path = (
            prefix
            + "/"
            + "/".join(
                quote(part, safe="") for part in release.path[len(registry) - 1 :]
            )
        )
        data = _download(host, port, path, tls, deadline)
        if content_integrity(data) != release.integrity:
            raise ValueError(
                f"Downloaded package source integrity check failed: {'/'.join(release.path)}"
            )
        staged.append((release, data))

    if read_file_bytes(_MANIFEST, _MANIFEST_LIMIT, root=root) != manifest_bytes or (
        resolve_catalog(root, registry, direct, keys)[1] != identity
    ):
        raise ValueError(
            "Project manifest or catalog changed during package acquisition"
        )

    published = 0
    for release, data in staged:
        parent = str(root.joinpath(*release.path).parent)
        create_canonical_directories(parent, missing_directories(parent), lambda: None)
        try:
            write_bytes_atomic(
                "/".join(release.path), data, root=root, replace_existing=False
            )
        except FileExistsError:
            read_package_source(root, release)
        else:
            published += 1
    return published

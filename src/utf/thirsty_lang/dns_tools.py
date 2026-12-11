"""Bounded address resolution for an already authorized absolute DNS name."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from collections.abc import Callable, Iterable
from ipaddress import IPv4Address, IPv6Address, ip_address
from pathlib import Path
from time import monotonic

MODULE = "thirst::dns"
LOOKUP_OP = "dns-lookup"
TARGET_PREFIX = f"{MODULE}.lookup:"
DEFAULT_TIMEOUT_MS = 5000
MAX_TIMEOUT_MS = 15000
MAX_ADDRESSES = 64
_NAME = re.compile(r"[a-zA-Z0-9.-]{1,254}")
_SYSTEM_ROOT = os.environ.get("SystemRoot") if os.name == "nt" else None

Address = IPv4Address | IPv6Address


def canonical_name(value: object) -> str:
    """Normalize a DNS spelling to the absolute name used by policy and the resolver."""
    from utf.thirsty_lang.url_tools import parse_http

    if type(value) is not str or _NAME.fullmatch(value) is None:
        raise ValueError("Expected an ASCII DNS name")
    parsed = parse_http("http://" + value)
    host = parsed["host"]
    if parsed["host_kind"] != "dns" or not isinstance(host, str):
        raise ValueError("Expected a DNS name instead of an IP address")
    return host if host.endswith(".") else host + "."


def checked_timeout(value: object) -> int:
    if type(value) is not int or not 1 <= value <= MAX_TIMEOUT_MS:
        raise ValueError(
            f"DNS timeout must be an Int from 1 to {MAX_TIMEOUT_MS} milliseconds"
        )
    return value


def _addresses(values: Iterable[object]) -> list[str]:
    addresses: set[Address] = set()
    for value in values:
        if type(value) is not str or len(value) > 45 or "%" in value:
            raise ValueError("Invalid address from the host resolver")
        address = ip_address(value)
        if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        addresses.add(address)
        if len(addresses) > MAX_ADDRESSES:
            raise ValueError("Host resolver returned too many addresses")
    if not addresses:
        raise ValueError("Host resolver returned no addresses")
    return [
        str(item)
        for item in sorted(addresses, key=lambda item: (item.version, int(item)))
    ]


def _resolve_absolute(name: str) -> list[str]:
    results = socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)
    values = []
    for family, _, _, _, address in results:
        if family == socket.AF_INET6 and (len(address) != 4 or address[-1]):
            raise ValueError("Invalid or scoped IPv6 address from the host resolver")
        if family in (socket.AF_INET, socket.AF_INET6):
            values.append(address[0])
    return _addresses(values)


def lookup(
    host: str,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    *,
    checkpoint: Callable[[], None] | None = None,
) -> list[str]:
    """Resolve an absolute name with an owned OS worker and a total wait limit."""
    name = canonical_name(host)
    deadline = monotonic() + checked_timeout(timeout_ms) / 1000
    if checkpoint is not None:
        checkpoint()
    worker_file = Path(__file__).resolve()
    # A Windows virtual-environment redirector can outlive its interpreter.
    python = getattr(sys, "_base_executable", None) or sys.executable
    environment = {"SystemRoot": _SYSTEM_ROOT} if _SYSTEM_ROOT else {}
    try:
        worker = subprocess.Popen(
            [python, "-I", "-B", str(worker_file), name],
            cwd=worker_file.parent,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise ValueError("DNS lookup failed") from None
    with worker:
        permit: bytes | None = b"\x01"
        try:
            while True:
                if checkpoint is not None:
                    checkpoint()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("DNS lookup timed out")
                try:
                    output, _ = worker.communicate(permit, timeout=min(0.05, remaining))
                except subprocess.TimeoutExpired:
                    permit = None
                    continue
                break
            if checkpoint is not None:
                checkpoint()
            if monotonic() >= deadline:
                raise TimeoutError("DNS lookup timed out")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate()
        if worker.returncode or len(output) > MAX_ADDRESSES * 50:
            raise ValueError("DNS lookup failed")
    resolved = json.loads(output)
    if type(resolved) is not list or resolved != _addresses(resolved):
        raise ValueError("Invalid address response from the host resolver")
    return resolved


def exports() -> dict:
    return {"lookup": lookup}


if __name__ == "__main__":
    if (
        len(sys.argv) != 2
        or _NAME.fullmatch(sys.argv[1]) is None
        or not sys.argv[1].endswith(".")
    ):
        raise SystemExit(2)
    if sys.stdin.buffer.read(1) != b"\x01":
        raise SystemExit(2)
    try:
        response = _resolve_absolute(sys.argv[1])
    except (OSError, ValueError):
        raise SystemExit(1) from None
    print(json.dumps(response, ensure_ascii=True), flush=True)

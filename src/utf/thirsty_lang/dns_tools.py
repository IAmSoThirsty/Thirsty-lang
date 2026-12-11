"""Bounded address resolution for an already authorized absolute DNS name."""

from __future__ import annotations

import json
import re
import socket
import sys
from collections.abc import Callable, Iterable
from ipaddress import IPv4Address, IPv6Address, ip_address

MODULE = "thirst::dns"
LOOKUP_OP = "dns-lookup"
TARGET_PREFIX = f"{MODULE}.lookup:"
DEFAULT_TIMEOUT_MS = 5000
MAX_TIMEOUT_MS = 15000
MAX_ADDRESSES = 64
_NAME = re.compile(r"[a-zA-Z0-9.-]{1,254}")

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
    from utf.thirsty_lang.network_worker import run_worker

    name = canonical_name(host)
    output = run_worker(
        __file__,
        name.encode("ascii"),
        label="DNS lookup",
        timeout_ms=checked_timeout(timeout_ms),
        output_limit=MAX_ADDRESSES * 50,
        checkpoint=checkpoint,
    )
    resolved = json.loads(output)
    if type(resolved) is not list or resolved != _addresses(resolved):
        raise ValueError("Invalid address response from the host resolver")
    return resolved


def exports() -> dict:
    return {"lookup": lookup}


if __name__ == "__main__":
    if len(sys.argv) != 1 or sys.stdin.buffer.read(1) != b"\x01":
        raise SystemExit(2)
    try:
        name = sys.stdin.buffer.read(255).decode("ascii")
        if _NAME.fullmatch(name) is None or not name.endswith("."):
            raise ValueError("Invalid absolute resolver name")
        response = _resolve_absolute(name)
    except (OSError, ValueError):
        raise SystemExit(1) from None
    print(json.dumps(response, ensure_ascii=True), flush=True)

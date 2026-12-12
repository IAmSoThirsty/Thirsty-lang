"""Bounded HTTP URL and UTF-8 component operations, with no ambient effects."""

import re
from ipaddress import IPv4Address, IPv6Address
from urllib.parse import quote_from_bytes, unquote_to_bytes

MODULE = "thirst::url"
PARSE_OP = "url-parse-http"
ENCODE_OP = "url-encode-component"
DECODE_OP = "url-decode-component"

MAX_URL_BYTES = 8192
_SCHEME = re.compile(r"(https?)://([^/?#]+)([^#]*)", re.ASCII | re.IGNORECASE)
_BRACKETED = re.compile(r"\[([0-9a-fA-F:.]+)\](?::([0-9]{1,5}))?")
_AUTHORITY = re.compile(r"([a-zA-Z0-9.-]+)(?::([0-9]{1,5}))?")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NUMERIC_LABEL = re.compile(r"(?:[0-9]+|0x[0-9a-f]*)")
_PCHAR = r"[A-Za-z0-9._~!$&'()*+,;=:@-]|%[0-9a-fA-F]{2}"
_PATH = re.compile(rf"(?:{_PCHAR}|/)*")
_QUERY = re.compile(rf"(?:{_PCHAR}|/|\?)*")
_COMPONENT = re.compile(r"(?:[a-zA-Z0-9._~-]|%[0-9a-fA-F]{2})*")


def _ascii_text(value: object) -> str:
    if type(value) is not str or len(value) > MAX_URL_BYTES or not value.isascii():
        raise ValueError("Expected ASCII URL text of at most 8192 bytes")
    return value


def _authority(value: str, scheme: str) -> tuple[str, str, int, str]:
    default_port = 443 if scheme == "https" else 80
    if value.startswith("["):
        match = _BRACKETED.fullmatch(value)
        if match is None:
            raise ValueError("Invalid bracketed IPv6 URL authority")
        spelling, port_text = match.groups()
        try:
            ipv6 = IPv6Address(spelling)
        except ValueError:
            raise ValueError("Invalid IPv6 URL host") from None
        mapped = ipv6.ipv4_mapped
        host = f"::ffff:{mapped}" if mapped is not None else ipv6.compressed
        kind, literal = "ipv6", f"[{host}]"
    else:
        match = _AUTHORITY.fullmatch(value)
        if match is None:
            raise ValueError("Invalid HTTP URL authority")
        spelling, port_text = match.groups()
        host = spelling.lower()
        qualified = host[:-1] if host.endswith(".") else host
        labels = qualified.split(".")
        if len(qualified) > 253 or any(
            _LABEL.fullmatch(label) is None for label in labels
        ):
            raise ValueError("Invalid DNS URL host")
        if _NUMERIC_LABEL.fullmatch(labels[-1]):
            try:
                host = str(IPv4Address(host))
            except ValueError:
                raise ValueError("Ambiguous numeric URL host") from None
            kind = "ipv4"
        else:
            kind = "dns"
        literal = host
    port = int(port_text) if port_text is not None else default_port
    if not 1 <= port <= 65535:
        raise ValueError("HTTP URL port must be from 1 through 65535")
    address = literal if port == default_port else f"{literal}:{port}"
    return host, kind, port, address


def parse_http(value: object) -> dict[str, str | int | None]:
    """Parse an absolute HTTP URL without resolving its host or rewriting its target."""
    url = _ascii_text(value)
    match = _SCHEME.fullmatch(url)
    if match is None:
        raise ValueError("Expected an absolute HTTP or HTTPS URL without a fragment")
    scheme, authority, tail = match.groups()
    if "@" in authority:
        raise ValueError("Credentials in HTTP URLs are unsupported")
    scheme = scheme.lower()
    host, kind, port, address = _authority(authority, scheme)
    path, question, query = tail.partition("?")
    path = path or "/"
    if (
        not path.startswith("/")
        or _PATH.fullmatch(path) is None
        or _QUERY.fullmatch(query) is None
    ):
        raise ValueError("Invalid HTTP URL path or query")
    return {
        "scheme": scheme,
        "host": host,
        "host_kind": kind,
        "port": port,
        "origin": f"{scheme}://{address}",
        "path": path,
        "query": query if question else None,
        "request_target": path + question + query,
    }


def encode_component(value: object) -> str:
    """Percent-encode UTF-8, leaving only URI unreserved ASCII characters."""
    if type(value) is not str or len(value) > MAX_URL_BYTES:
        raise ValueError("Expected bounded URL component text")
    try:
        data = value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("URL component must contain Unicode scalars") from None
    encoded = quote_from_bytes(data, safe="-._~")
    return _ascii_text(encoded)


def decode_component(value: object) -> str:
    """Decode one isolated component. Raw URL delimiters require escaping."""
    component = _ascii_text(value)
    if _COMPONENT.fullmatch(component) is None:
        raise ValueError("Invalid URL component escape or delimiter")
    try:
        return unquote_to_bytes(component).decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("URL component must decode to UTF-8") from None


def exports() -> dict:
    return {
        "parse_http": parse_http,
        "encode_component": encode_component,
        "decode_component": decode_component,
    }

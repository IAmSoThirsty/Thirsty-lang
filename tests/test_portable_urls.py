"""Portable HTTP URL parsing, bounded encoding and governed host conformance."""

import json
import shutil
from io import BytesIO, StringIO

import pytest

from utf.thirsty_lang import js_policy, url_tools

from .test_js_source_modules import launch, write

ALLOW = (
    'when action == "import" and target == "thirst::url" => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


@pytest.mark.parametrize(
    ("url", "kind", "origin", "host", "port", "path", "query", "target"),
    [
        (
            "HTTPS://EXAMPLE.NET:00443/x/../y?x=%2f+",
            "dns",
            "https://example.net",
            "example.net",
            443,
            "/x/../y",
            "x=%2f+",
            "/x/../y?x=%2f+",
        ),
        (
            "http://localhost",
            "dns",
            "http://localhost",
            "localhost",
            80,
            "/",
            None,
            "/",
        ),
        (
            "http://EXAMPLE.NET.?",
            "dns",
            "http://example.net.",
            "example.net.",
            80,
            "/",
            "",
            "/?",
        ),
        (
            "http://192.0.2.1:8080//",
            "ipv4",
            "http://192.0.2.1:8080",
            "192.0.2.1",
            8080,
            "//",
            None,
            "//",
        ),
        (
            "https://[2001:0DB8::0001]:8443/?x=?",
            "ipv6",
            "https://[2001:db8::1]:8443",
            "2001:db8::1",
            8443,
            "/",
            "x=?",
            "/?x=?",
        ),
        (
            "http://[::ffff:192.0.2.1]:80",
            "ipv6",
            "http://[::ffff:192.0.2.1]",
            "::ffff:192.0.2.1",
            80,
            "/",
            None,
            "/",
        ),
    ],
)
def test_authority_is_normalized_without_rewriting_request_target(
    url, kind, origin, host, port, path, query, target
):
    parsed = url_tools.parse_http(url)
    assert parsed == {
        "scheme": origin.split(":", 1)[0],
        "host": host,
        "host_kind": kind,
        "port": port,
        "origin": origin,
        "path": path,
        "query": query,
        "request_target": target,
    }


def test_ipv4_mapped_ipv6_has_one_canonical_origin():
    assert url_tools.parse_http("HTTP://[0:0:0:0:0:FFFF:C000:0201]:80/") == (
        url_tools.parse_http("http://[::ffff:192.0.2.1]/")
    )


@pytest.mark.parametrize(
    "url",
    [
        "",
        "/relative",
        "file:///tmp/file",
        "HTTPS:example.net",
        "http:///local",
        "http://reader@example.net/path",
        "http://reader:secret@example.net/",
        "http://example.net/#fragment",
        "http://example.net:/",
        "http://example.net:0/",
        "http://example.net:65536/",
        "http://example.net:0065536/",
        "http://example.net:+443/",
        "http://0127.0.0.1/",
        "http://127.1/",
        "http://2130706433/",
        "http://0x7f000001/",
        "http://subdomain.123/",
        "http://192.0.2.1./",
        "http://[invalid]:80/",
        "http://[fe80::1%25lan]:80/",
        "http://[v1.host]/",
        "http://::1/",
        "http://-host.invalid/",
        "http://host-.invalid/",
        "http://a..invalid/",
        "http://é.invalid/",
        "http://example.net/a\\b",
        "http://example.net/a%1",
        "http://example.net/?x=%Q0",
        "http://example.net/a b",
        "http://example.net/a\n",
        "http://example.net/?header=\x00",
        "http://example.net/%",
        "https://exa%6dple.net/",
        "https://example.net/a[b]",
        "https://example.net/" + "a" * url_tools.MAX_URL_BYTES,
    ],
)
def test_invalid_urls_fail_closed(url):
    with pytest.raises(ValueError):
        url_tools.parse_http(url)


def test_component_encoding_is_strict_and_reversible():
    raw = "💧 & ? # / + % \x00~AZ-._09"
    encoded = url_tools.encode_component(raw)
    assert encoded == "%F0%9F%92%A7%20%26%20%3F%20%23%20%2F%20%2B%20%25%20%00~AZ-._09"
    assert url_tools.decode_component(encoded) == raw
    assert url_tools.decode_component("%7e") == "~"
    assert url_tools.decode_component("") == url_tools.encode_component("") == ""
    for component in ("%", "%G0", "%FF", "%ED%A0%80", "+", "/", "ä", "a b"):
        with pytest.raises(ValueError):
            url_tools.decode_component(component)
    with pytest.raises(ValueError, match="Unicode scalars"):
        url_tools.encode_component("\ud800")
    with pytest.raises(ValueError, match="8192"):
        url_tools.encode_component(" " * (url_tools.MAX_URL_BYTES // 3 + 1))


def test_private_url_broker_requires_import_authority():
    request = {
        "op": url_tools.PARSE_OP,
        "policy": ALLOW,
        "authority": "url-reader",
        "value": "https://example.net",
        "effects": [],
    }

    def serve(policy):
        output, error = BytesIO(), StringIO()
        args = BytesIO(json.dumps({**request, "policy": policy}).encode("ascii"))
        status = js_policy._serve(args, output, error, private_json=True)
        return status, output.getvalue(), error.getvalue()

    status, output, error = serve(ALLOW)
    assert status == 0 and not error
    native = json.loads(output)
    assert ["port", ["int", "443"]] in native[1]
    status, output, error = serve("when true => DENY\n")
    assert status == 2 and not output and "import thirst::url" in error


def test_url_profile_has_typed_port_and_governed_node_parity(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node is required for portable URL verification")
    source = write(
        tmp_path / "endpoint.thirsty",
        """import "thirst::url" as url
glass endpoint_port(text: String) -> Int effects [] {
    drink parsed = url.parse_http(text)
    return parsed["port"] + 1
}
drink parsed = url.parse_http("HTTPS://EXAMPLE.NET:00443/jobs/../next?q=%E2%98%83")
pour parsed["origin"]
pour endpoint_port("HTTPS://EXAMPLE.NET")
pour parsed["request_target"]
pour url.encode_component("north & west")
pour url.decode_component("north%20%26%20west")
spillage { pour url.parse_http("http://0x7f000001") }
error { pour "invalid authority" }
""",
    )
    policy = write(tmp_path / "endpoint.tarl", ALLOW)
    launch(tmp_path, "build", source, "--policy", policy)
    expected = "https://example.net\n444\n/jobs/../next?q=%E2%98%83\nnorth%20%26%20west\nnorth & west\ninvalid authority\n"
    for host, artifact in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            artifact,
            "--policy",
            policy,
            "--authority",
            "url-reader",
            "--timeout-seconds",
            45,
            output=expected,
        )

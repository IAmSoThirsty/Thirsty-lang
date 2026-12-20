"""Exercise the installed Thirsty source language server over real pipes."""

import io
import json
import subprocess
import sys

import pytest

from utf.thirsty_lang.source_limits import MAX_SOURCE_BYTES

URI = "file:///project/readings.thirsty"


def _frame(body: bytes) -> bytes:
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def rpc(method, params=None, *, request=None):
    message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    if request is not None:
        message["id"] = request
    return _frame(json.dumps(message).encode("utf-8"))


def read_frames(wire):
    stream = io.BytesIO(wire)
    result = []
    while header := stream.readline():
        key, value = header.split(b": ", 1)
        assert key == b"Content-Length"
        assert stream.readline() == b"\r\n"
        body = stream.read(int(value))
        assert len(body) == int(value)
        result.append(json.loads(body))
    return result


def run_server(tmp_path, *input_frames, status=0):
    response = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.thirsty_lang.cli",
            "lsp",
            "--language",
            "thirsty",
            "--stdio",
        ],
        input=b"".join(input_frames),
        cwd=tmp_path,
        capture_output=True,
        timeout=45,
    )
    assert response.returncode == status, (response.stdout, response.stderr)
    return read_frames(response.stdout), response.stderr


def did_open(text, version=1, uri=URI):
    return rpc(
        "textDocument/didOpen",
        {
            "textDocument": {
                "uri": uri,
                "languageId": "thirsty-lang",
                "version": version,
                "text": text,
            }
        },
    )


def did_change(text, version, uri=URI):
    return rpc(
        "textDocument/didChange",
        {
            "textDocument": {"uri": uri, "version": version},
            "contentChanges": [{"text": text}],
        },
    )


def test_arity_message_preserves_the_utf16_call_span_without_the_index_key(tmp_path):
    call = 'ops["private 🍹 key"]()'
    text = (
        "glass identity(n: Int) -> Int { return n }\n"
        'drink ops = {"private 🍹 key": identity}\n' + call + "\n"
    )
    messages, stderr = run_server(
        tmp_path,
        rpc("initialize", {"capabilities": {}}, request=1),
        rpc("initialized", {}),
        did_open(text),
        rpc("shutdown", request=2),
        rpc("exit"),
    )
    assert not stderr
    _, published, _ = messages
    assert published["method"] == "textDocument/publishDiagnostics"
    (diagnostic,) = published["params"]["diagnostics"]
    assert diagnostic["code"] == "E030"
    assert (
        diagnostic["message"] == "Call arity mismatch for ops[...] (expected 1, got 0)"
    )
    assert diagnostic["range"] == {
        "start": {"line": 2, "character": 0},
        "end": {"line": 2, "character": len(call.encode("utf-16-le")) // 2},
    }


def test_versioned_utf16_diagnostics_and_nested_source_outline(tmp_path):
    declaration = (
        "type Count = Int\r\n"
        "glass expand(input: Count) -> Count {\r\n"
        "    glass step(unit: Count) -> Count { return unit + 1 }\r\n"
        "    return step(input)\r\n"
        "}\r\n"
    )
    prefix = 'pour "🥤" + '
    text = declaration + prefix + "missing\r\n"
    doc = {"textDocument": {"uri": URI}}
    messages, stderr = run_server(
        tmp_path,
        rpc(
            "initialize",
            {
                "capabilities": {
                    "textDocument": {
                        "documentSymbol": {"hierarchicalDocumentSymbolSupport": True}
                    }
                }
            },
            request="init",
        ),
        rpc("initialized", {}),
        did_open(text),
        rpc("textDocument/documentSymbol", doc, request=1),
        did_change(declaration + prefix + '"clear"', 3),
        did_change(text, 2),
        rpc("textDocument/didClose", doc),
        rpc("textDocument/documentSymbol", doc, request=2),
        rpc("shutdown", request=3),
        rpc("exit"),
    )
    assert stderr == b""
    init, first, outline, fixed, closed, empty, done = messages
    assert init["id"] == "init"
    assert init["result"]["capabilities"] == {
        "positionEncoding": "utf-16",
        "textDocumentSync": {"openClose": True, "change": 1},
        "documentSymbolProvider": True,
    }
    assert first["method"] == "textDocument/publishDiagnostics"
    assert first["params"]["version"] == 1
    unknown = next(d for d in first["params"]["diagnostics"] if d["code"] == "E011")
    col = len(prefix.encode("utf-16-le")) // 2
    assert unknown["range"] == {
        "start": {"line": 5, "character": col},
        "end": {"line": 5, "character": col + len("missing")},
    }
    assert unknown["severity"] == 1 and unknown["source"] == "thirsty-lang"
    type_alias, function = outline["result"]
    assert type_alias["name"] == "Count" and type_alias["detail"] == "Int"
    assert type_alias["selectionRange"] == {
        "start": {"line": 0, "character": 5},
        "end": {"line": 0, "character": 10},
    }
    assert function["name"] == "expand"
    assert [child["name"] for child in function["children"]] == ["step"]
    assert fixed["params"] == {"uri": URI, "version": 3, "diagnostics": []}
    assert closed["params"] == {"uri": URI, "diagnostics": []}
    assert empty["result"] == [] and done == {"jsonrpc": "2.0", "id": 3, "result": None}


def test_source_session_checks_buffer_without_touching_its_import(tmp_path):
    (tmp_path / "bad.thirsty").write_text(
        "not a valid source file @@", encoding="utf-8"
    )
    uri = (tmp_path / "buffer.thirsty").as_uri()
    source = (
        'import "./bad.thirsty" as absent\n'
        "glass outer() {\n    glass inner() { return absent.read() }\n    return inner()\n}\n"
        'pour "This source is data for the checker"\n'
    )
    messages, stderr = run_server(
        tmp_path,
        rpc("initialize", request=1),
        did_open("drink x: =}", uri=uri),
        did_change(source, 2, uri),
        rpc("textDocument/documentSymbol", {"textDocument": {"uri": uri}}, request=2),
        rpc("shutdown", request=3),
        rpc("exit"),
    )
    assert stderr == b""
    assert messages[1]["params"]["diagnostics"]
    assert all(item["code"] == "E901" for item in messages[1]["params"]["diagnostics"])
    assert messages[2]["params"] == {"uri": uri, "version": 2, "diagnostics": []}
    outer, inner = messages[3]["result"]
    assert outer["name"] == "outer" and inner["name"] == "inner"
    assert inner["containerName"] == "outer" and inner["location"]["uri"] == uri


def test_invalid_requests_and_json_recover_without_contract_drift(tmp_path):
    messages, stderr = run_server(
        tmp_path,
        _frame(b'{"jsonrpc":2.0,broken}'),
        rpc("textDocument/documentSymbol", request=1),
        rpc("initialize", request=2),
        rpc("initialize", request=3),
        rpc("textDocument/documentSymbol", [], request=4),
        rpc("thirsty/unknown", request=5),
        rpc("shutdown", request=6),
        rpc("textDocument/documentSymbol", request=7),
        rpc("exit"),
    )
    assert stderr == b""
    errors = {msg["id"]: msg["error"]["code"] for msg in messages if "error" in msg}
    assert errors == {
        None: -32700,
        1: -32002,
        3: -32600,
        4: -32602,
        5: -32601,
        7: -32600,
    }
    assert [msg["id"] for msg in messages if "result" in msg] == [2, 6]


@pytest.mark.parametrize(
    "frame",
    [
        b"Content-Length: 9999999999\r\n\r\n",
        b"Content-Length: 2\r\ncontent-length: 2\r\n\r\n{}",
        b"Content-Length: 3\r\n\r\n{}",
        b"X-Test: " + b"x" * 4096 + b"\r\n\r\n",
    ],
)
def test_invalid_framing_exits_cleanly(tmp_path, frame):
    messages, stderr = run_server(tmp_path, frame, status=1)
    assert messages == []
    assert stderr.startswith(b"thirsty lsp: ")


def test_source_limits_and_invalid_unicode_are_versioned_diagnostics(tmp_path):
    messages, stderr = run_server(
        tmp_path,
        rpc("initialize", request=1),
        did_open(" " * (MAX_SOURCE_BYTES + 1)),
        did_change("\ud800", 2),
        did_change("drink recovered: Int = 1", 3),
        rpc("shutdown", request=2),
        rpc("exit"),
    )
    assert stderr == b""
    assert "byte UTF-8 limit" in messages[1]["params"]["diagnostics"][0]["message"]
    assert "invalid Unicode" in messages[2]["params"]["diagnostics"][0]["message"]
    assert messages[3]["params"] == {"uri": URI, "version": 3, "diagnostics": []}


def test_exit_without_shutdown_reports_abnormal_end(tmp_path):
    messages, stderr = run_server(tmp_path, rpc("exit"), status=1)
    assert messages == [] and stderr == b""


def test_limited_documents_clear_their_warning_on_close(tmp_path):
    accepted = [f"file:///project/doc{index}.thirsty" for index in range(64)]
    frames = [did_open("drink value = 1", uri=uri) for uri in accepted]
    messages, stderr = run_server(
        tmp_path,
        rpc("initialize", request=1),
        *frames,
        did_open("drink new_value = 2", uri=URI),
        rpc("textDocument/didClose", {"textDocument": {"uri": URI}}),
        rpc("textDocument/didClose", {"textDocument": {"uri": accepted[0]}}),
        did_open("drink new_value = 2", uri=URI),
        rpc("shutdown", request=2),
        rpc("exit"),
    )
    assert stderr == b""
    for message in messages[1:65]:
        assert message["params"]["diagnostics"] == []
    limited, closed, _, admitted = messages[65:69]
    assert "open document limit" in limited["params"]["diagnostics"][0]["message"]
    assert closed["params"] == {"uri": URI, "diagnostics": []}
    assert admitted["params"] == {"uri": URI, "version": 1, "diagnostics": []}

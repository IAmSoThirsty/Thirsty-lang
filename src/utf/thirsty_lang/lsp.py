"""Thirsty source language server using JSON-RPC over standard streams."""

import json
import sys
from dataclasses import dataclass
from typing import BinaryIO

from utf.lsp_transport import InvalidFrame, read_body, write_message
from utf.thirsty_lang.lsp_source import analyze_document
from utf.thirsty_lang.source_limits import MAX_SOURCE_BYTES

# A client can encode each ASCII source byte with a six-byte JSON escape.
_MESSAGE_LIMIT = 6 * MAX_SOURCE_BYTES + 128 * 1024
_DOCUMENT_LIMIT = 64


class _RequestError(ValueError):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class _Document:
    version: int
    symbols: list[dict]


def _object(value) -> dict:
    if not isinstance(value, dict):
        raise _RequestError(-32602, "Expected object parameters")
    return value


def _integer(value) -> int:
    if type(value) is not int or not -(2**31) <= value < 2**31:
        raise _RequestError(-32602, "Expected a 32-bit document version")
    return value


def _uri(document: dict) -> str:
    uri = document.get("uri")
    if not isinstance(uri, str) or not 0 < len(uri) <= 16_384:
        raise _RequestError(-32602, "Expected a bounded document URI")
    return uri


def _non_json_number(_value: str):
    raise ValueError("Non-finite JSON number")


def _flatten_symbols(uri: str, symbols: list[dict]) -> list[dict]:
    # Flat symbol responses repeat the URI for every location.
    limit = MAX_SOURCE_BYTES // len(json.dumps(uri))
    result: list[dict] = []

    def collect(entries: list[dict], parent: str | None = None) -> None:
        for symbol in entries:
            if len(result) >= limit:
                return
            entry = {
                "name": symbol["name"],
                "kind": symbol["kind"],
                "location": {"uri": uri, "range": symbol["selectionRange"]},
            }
            if parent is not None and len(parent) <= 256:
                entry["containerName"] = parent
            result.append(entry)
            collect(symbol.get("children", []), symbol["name"])

    collect(symbols)
    return result


class ThirstyLanguageServer:
    def __init__(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        self.stdin = stdin
        self.stdout = stdout
        self.phase = "new"
        self.hierarchical = False
        self.documents: dict[str, _Document] = {}

    def run(self) -> int:
        while True:
            try:
                body = read_body(self.stdin, limit=_MESSAGE_LIMIT)
            except InvalidFrame as exc:
                print(f"thirsty lsp: {exc}", file=sys.stderr)
                return 1
            if body is None:
                return int(self.phase != "shutdown")
            try:
                message = json.loads(
                    body.decode("utf-8"), parse_constant=_non_json_number
                )
            except (ValueError, RecursionError):
                self._error(None, -32700, "Invalid JSON")
                continue
            status = self._dispatch(message)
            if status is not None:
                return status

    def _error(self, msg_id, code: int, message: str) -> None:
        write_message(
            self.stdout,
            {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": code, "message": message},
            },
        )

    def _dispatch(self, message) -> int | None:
        if not isinstance(message, dict):
            self._error(None, -32600, "Invalid Request")
            return None
        method = message.get("method")
        msg_id = message.get("id")
        request = "id" in message
        if (
            message.get("jsonrpc") != "2.0"
            or not isinstance(method, str)
            or (request and type(msg_id) not in (int, str))
        ):
            self._error(None, -32600, "Invalid Request")
            return None
        if method == "exit" and not request:
            return int(self.phase != "shutdown")
        try:
            params = message.get("params", {})
            if request:
                result = self._request(method, params)
                write_message(
                    self.stdout, {"jsonrpc": "2.0", "id": msg_id, "result": result}
                )
            elif self.phase == "active":
                self._notification(method, params)
        except _RequestError as exc:
            if request:
                self._error(msg_id, exc.code, str(exc))
        return None

    def _request(self, method: str, params):
        if self.phase == "shutdown":
            raise _RequestError(-32600, "Server has shut down")
        if method == "initialize" and self.phase == "new":
            capabilities = _object(_object(params).get("capabilities", {}))
            text = _object(capabilities.get("textDocument", {}))
            symbols = _object(text.get("documentSymbol", {}))
            self.hierarchical = symbols.get("hierarchicalDocumentSymbolSupport") is True
            self.phase = "active"
            return {
                "capabilities": {
                    "positionEncoding": "utf-16",
                    "textDocumentSync": {"openClose": True, "change": 1},
                    "documentSymbolProvider": True,
                },
                "serverInfo": {"name": "thirsty-lang-lsp"},
            }
        if self.phase == "new":
            raise _RequestError(-32002, "Server is not initialized")
        if method == "initialize":
            raise _RequestError(-32600, "Server is already initialized")
        if method == "shutdown":
            self.phase = "shutdown"
            self.documents.clear()
            return None
        if method == "textDocument/documentSymbol":
            uri = _uri(_object(_object(params).get("textDocument")))
            document = self.documents.get(uri)
            if document is None:
                return []
            if self.hierarchical:
                return document.symbols
            return _flatten_symbols(uri, document.symbols)
        raise _RequestError(-32601, "Method not found")

    def _notification(self, method: str, params) -> None:
        if method not in (
            "textDocument/didOpen",
            "textDocument/didChange",
            "textDocument/didClose",
        ):
            return
        params = _object(params)
        incoming = _object(params.get("textDocument"))
        uri = _uri(incoming)
        previous = self.documents.get(uri)
        if method == "textDocument/didClose":
            self.documents.pop(uri, None)
            self._publish(uri, None, [])
            return
        version = _integer(incoming.get("version"))
        if method == "textDocument/didOpen":
            if previous is not None:
                return
            if len(self.documents) >= _DOCUMENT_LIMIT:
                self._publish(
                    uri,
                    version,
                    [
                        {
                            "range": {
                                "start": {"line": 0, "character": 0},
                                "end": {"line": 0, "character": 0},
                            },
                            "severity": 2,
                            "source": "thirsty-lang",
                            "message": "Thirsty language server has reached its open document limit",
                        }
                    ],
                )
                return
            text = incoming.get("text")
        else:
            if previous is None or version <= previous.version:
                return
            changes = params.get("contentChanges")
            if not isinstance(changes, list) or not changes:
                return
            for change in changes:
                if "range" in _object(change) or not isinstance(
                    change.get("text"), str
                ):
                    raise _RequestError(-32602, "Expected a full document update")
            text = changes[-1]["text"]
        if not isinstance(text, str):
            raise _RequestError(-32602, "Expected document text")
        diagnostics, symbols = analyze_document(text)
        self.documents[uri] = _Document(version, symbols)
        self._publish(uri, version, diagnostics)

    def _publish(self, uri: str, version: int | None, diagnostics: list[dict]) -> None:
        params: dict = {"uri": uri, "diagnostics": diagnostics}
        if version is not None:
            params["version"] = version
        write_message(
            self.stdout,
            {
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": params,
            },
        )


def run_stdio() -> int:
    return ThirstyLanguageServer(sys.stdin.buffer, sys.stdout.buffer).run()

"use strict";

const assert = require("assert/strict");
const test = require("node:test");
const { FrameReader, SourceClient } = require("../vscode-extension/lsp-client");

function frame(value) {
    const payload = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...value }), "utf8");
    return Buffer.concat([Buffer.from(`Content-Length: ${payload.length}\r\n\r\n`), payload]);
}

test("accepts split UTF-8 frames and several messages in a pipe read", () => {
    const reader = new FrameReader();
    const events = [];
    const first = { id: 1, result: "Signal 🥤" };
    const second = { method: "textDocument/publishDiagnostics", params: {} };
    const bytes = Buffer.concat([frame(first), frame(second)]);
    const middle = bytes.indexOf(Buffer.from("🥤")) + 2;
    reader.push(bytes.subarray(0, 8), item => events.push(item));
    reader.push(bytes.subarray(8, middle), item => events.push(item));
    assert.deepEqual(events, []);
    reader.push(bytes.subarray(middle), item => events.push(item));
    assert.deepEqual(events, [
        { jsonrpc: "2.0", ...first },
        { jsonrpc: "2.0", ...second },
    ]);
});

test("rejects contradictory lengths, oversized headers and invalid UTF-8", () => {
    for (const bytes of [
        Buffer.from("Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}"),
        Buffer.from("Content-Length: 99999999\r\n\r\n"),
        Buffer.alloc(5000, 0x61),
        Buffer.concat([Buffer.from("Content-Length: 1\r\n\r\n"), Buffer.from([0xff])]),
    ]) {
        assert.throws(() => new FrameReader().push(bytes, () => assert.fail("Unexpected accepted frame")));
    }
});

test("a compiler process requires an absolute executable", () => {
    assert.throws(() => new SourceClient("thirsty", () => {}, () => {}), /absolute/);
});

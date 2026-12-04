"use strict";

const { constants, promises: fs } = require("fs");
const vscode = require("vscode");
const { decodeFrame, MAX_FRAME_SIZE } = require("./tscgb-frame");
const { startSourceService } = require("./source-service");

const VIEW_TYPE = "thirsty-lang-utf.tscgbFrame";
let stopSourceService;

async function readFrame(uri) {
    if (uri.scheme !== "file") {
        throw new Error("The TSCG-B viewer opens local files.");
    }
    const flags = constants.O_RDONLY | (constants.O_NONBLOCK ?? 0);
    const file = await fs.open(uri.fsPath, flags);
    try {
        const stat = await file.stat();
        if (!stat.isFile() || stat.size > MAX_FRAME_SIZE) {
            throw new Error("Expected a file containing one TSCG-B text frame, at most 65,579 bytes.");
        }
        // Read one extra byte to detect growth without allocating from a claimed size.
        const bytes = Buffer.alloc(MAX_FRAME_SIZE + 1);
        let offset = 0;
        while (offset < bytes.length) {
            const { bytesRead } = await file.read(bytes, offset, bytes.length - offset, offset);
            if (bytesRead === 0) break;
            offset += bytesRead;
        }
        return decodeFrame(bytes.subarray(0, offset));
    } finally {
        await file.close();
    }
}

function escapeText(text) {
    const escaped = { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;", "\0": "\\u0000" };
    return text.replace(/[&<>\r\0]/gu, character => escaped[character]);
}

function page(content) {
    return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TSCG-B Frame</title>
<style>
body { padding: 1rem; }
dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 0.5rem 1rem; }
dd { margin: 0; overflow-wrap: anywhere; }
pre { padding: 1rem; white-space: pre-wrap; overflow-wrap: anywhere; background: var(--vscode-textCodeBlock-background); }
code { font-family: var(--vscode-editor-font-family), monospace; }
</style>
</head>
<body>
<main>
<h1>TSCG-B Frame</h1>
${content}
</main>
</body>
</html>`;
}

function activate(context) {
    context.subscriptions.push(vscode.window.registerCustomEditorProvider(VIEW_TYPE, {
        openCustomDocument(uri) {
            return { uri, dispose() {} };
        },
        async resolveCustomEditor(document, panel, token) {
            let content;
            try {
                const frame = await readFrame(document.uri);
                content = `<p>Version 1. Read-only UTF-8 preview.</p>
<dl>
<dt>Payload bytes</dt><dd>${frame.payloadLength}</dd>
<dt>CRC32 verified</dt><dd><code>${frame.crc32}</code></dd>
<dt>SHA-256 verified</dt><dd><code>${frame.sha256}</code></dd>
</dl>
<h2>Payload</h2>
<pre id="payload"><code>${escapeText(frame.text)}</code></pre>`;
            } catch (error) {
                content = `<p role="alert"><strong>Unable to preview this frame.</strong> ${escapeText(error.message)}</p>`;
            }
            if (token.isCancellationRequested) return;
            panel.webview.options = { enableScripts: false, localResourceRoots: [] };
            panel.webview.html = page(content);
        },
    }, { supportsMultipleEditorsPerDocument: true }));
    stopSourceService = startSourceService(context);
}

function deactivate() {
    return stopSourceService?.();
}

module.exports = { activate, deactivate };

"use strict";

const { isAbsolute } = require("path");
const vscode = require("vscode");
const { SourceClient } = require("./lsp-client");

const SETTING = "thirstyLang.compilerPath";
const LANGUAGE = "thirsty-lang";
const SOURCE_LIMIT = 1024 * 1024;
const DOCUMENT_LIMIT = 64;
const SELECTOR = ["file", "untitled"].map(scheme => ({ scheme, language: LANGUAGE }));

function eligible(document) {
    return document.languageId === LANGUAGE && ["file", "untitled"].includes(document.uri.scheme);
}

function readRange(value, document) {
    const values = [value?.start?.line, value?.start?.character, value?.end?.line, value?.end?.character];
    if (values.some(n => !Number.isSafeInteger(n) || n < 0)) return null;
    const start = new vscode.Position(values[0], values[1]);
    const end = new vscode.Position(values[2], values[3]);
    if (end.isBefore(start)) return null;
    return document.validateRange(new vscode.Range(start, end));
}

function convertSymbols(items, document, depth = 0, budget = { remaining: 2048 }) {
    if (!Array.isArray(items) || depth >= 64) return [];
    const converted = [];
    for (const item of items.slice(0, 2048)) {
        if (!budget.remaining) break;
        if (typeof item?.name !== "string" || !item.name ||
            !Number.isInteger(item.kind) || item.kind < 1 || item.kind > 26) continue;
        const range = readRange(item.range, document);
        const selection = readRange(item.selectionRange, document);
        if (!range || !selection || !range.contains(selection)) continue;
        const detail = typeof item.detail === "string" ? item.detail : "";
        const symbol = new vscode.DocumentSymbol(item.name, detail, item.kind - 1, range, selection);
        budget.remaining -= 1;
        symbol.children = convertSymbols(item.children, document, depth + 1, budget);
        converted.push(symbol);
    }
    return converted;
}

function startSourceService(context) {
    const diagnostics = vscode.languages.createDiagnosticCollection("thirsty-lang");
    const output = vscode.window.createOutputChannel("Thirsty Source");
    const timers = new Map();
    let current;
    let failedPath;
    let stopped = false;

    function retire() {
        const previous = current;
        current = undefined;
        diagnostics.clear();
        previous?.symbolProvider?.dispose();
        return previous?.client.stop();
    }

    function failed(session, error) {
        if (current !== session) return;
        failedPath = session.executable;
        output.appendLine(error.message);
        void retire();
    }

    function publish(session, params) {
        if (current !== session || !Array.isArray(params?.diagnostics)) return;
        if (!Number.isSafeInteger(params.version) || session.sent.get(params.uri) !== params.version) return;
        const document = vscode.workspace.textDocuments.find(doc => doc.uri.toString() === params.uri);
        if (!document || document.version !== params.version) return;
        const values = [];
        for (const item of params.diagnostics.slice(0, 64)) {
            if (typeof item?.message !== "string") continue;
            const range = readRange(item.range, document);
            if (!range) continue;
            const severity = [1, 2, 3, 4].includes(item.severity) ? item.severity - 1 : vscode.DiagnosticSeverity.Error;
            const value = new vscode.Diagnostic(range, item.message, severity);
            value.source = "thirsty-lang";
            if (typeof item.code === "string" || Number.isSafeInteger(item.code)) value.code = item.code;
            values.push(value);
        }
        diagnostics.set(document.uri, values);
    }

    function unsync(session, uri) {
        if (session.sent.delete(uri)) session.client.notify("textDocument/didClose", { textDocument: { uri } });
    }

    function showLimit(document, message, severity) {
        const start = new vscode.Position(0, 0);
        const diagnostic = new vscode.Diagnostic(new vscode.Range(start, start), message, severity);
        diagnostic.source = "thirsty-lang";
        diagnostics.set(document.uri, [diagnostic]);
    }

    function fillSlots(session, excludedUri) {
        // VS Code owns the waiting documents, so the client only tracks
        // documents it has admitted and always reads the latest snapshot.
        for (const document of vscode.workspace.textDocuments) {
            if (current !== session || session.sent.size >= DOCUMENT_LIMIT) break;
            const uri = document.uri.toString();
            if (uri !== excludedUri && !session.sent.has(uri)) sync(session, document);
        }
    }

    function sync(session, document) {
        if (current !== session || !session.client.initialized || document.isClosed || !eligible(document)) return false;
        const uri = document.uri.toString();
        const version = document.version;
        const oldVersion = session.sent.get(uri);
        if (oldVersion === version) return true;
        if (oldVersion === undefined && session.sent.size >= DOCUMENT_LIMIT) {
            showLimit(document, "Waiting for a free Thirsty source document slot", vscode.DiagnosticSeverity.Warning);
            return false;
        }
        try {
            const end = document.lineAt(document.lineCount - 1).range.end;
            const text = document.offsetAt(end) <= SOURCE_LIMIT ? document.getText() : null;
            if (text === null || Buffer.byteLength(text, "utf8") > SOURCE_LIMIT) {
                unsync(session, uri);
                showLimit(document, "Source exceeds the 1 MiB UTF-8 limit", vscode.DiagnosticSeverity.Error);
                if (oldVersion !== undefined) fillSlots(session, uri);
                return false;
            }
            const textDocument = { uri, version };
            if (oldVersion === undefined) {
                session.client.notify("textDocument/didOpen", {
                    textDocument: { ...textDocument, languageId: LANGUAGE, text },
                });
            } else {
                session.client.notify("textDocument/didChange", {
                    textDocument, contentChanges: [{ text }],
                });
            }
            session.sent.set(uri, version);
            return true;
        } catch (error) {
            failed(session, error);
            return false;
        }
    }

    function getSession() {
        if (stopped || !vscode.workspace.isTrusted) return undefined;
        if (current) return current;
        const setting = vscode.workspace.getConfiguration("thirstyLang").inspect("compilerPath");
        const executable = setting?.globalValue;
        if (typeof executable !== "string" || !executable || failedPath === executable) return undefined;
        if (!isAbsolute(executable)) {
            output.appendLine(`${SETTING} expects an absolute path to the installed thirsty executable`);
            failedPath = executable;
            return undefined;
        }
        const session = { executable, sent: new Map() };
        try {
            session.client = new SourceClient(executable, params => publish(session, params), error => failed(session, error));
        } catch (error) {
            failedPath = executable;
            output.appendLine(error.message);
            return undefined;
        }
        current = session;
        void session.client.initialize().then(() => {
            if (current !== session) return;
            session.symbolProvider = vscode.languages.registerDocumentSymbolProvider(SELECTOR, {
                provideDocumentSymbols: (document, token) => provideSymbols(session, document, token),
            });
            for (const document of vscode.workspace.textDocuments) sync(session, document);
        }).catch(error => failed(session, error));
        return session;
    }

    async function provideSymbols(session, document, token) {
        if (token.isCancellationRequested || !sync(session, document)) return [];
        const version = document.version;
        try {
            const items = await session.client.request("textDocument/documentSymbol", {
                textDocument: { uri: document.uri.toString() },
            });
            if (token.isCancellationRequested || current !== session || document.isClosed ||
                document.version !== version) return [];
            return convertSymbols(items, document);
        } catch (error) {
            if (current === session) output.appendLine(error.message);
            return [];
        }
    }

    function opened(document) {
        if (!eligible(document)) return;
        const session = getSession();
        if (session) sync(session, document);
    }

    function cancelTimer(uri) {
        clearTimeout(timers.get(uri));
        timers.delete(uri);
    }

    function refresh() {
        failedPath = undefined;
        void retire();
        for (const document of vscode.workspace.textDocuments) opened(document);
    }

    context.subscriptions.push(
        diagnostics,
        output,
        vscode.workspace.onDidOpenTextDocument(opened),
        vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => {
            if (!eligible(document) || !contentChanges.length) return;
            const uri = document.uri.toString();
            cancelTimer(uri);
            timers.set(uri, setTimeout(() => {
                timers.delete(uri);
                opened(document);
            }, 125));
        }),
        vscode.workspace.onDidCloseTextDocument(document => {
            const uri = document.uri.toString();
            cancelTimer(uri);
            diagnostics.delete(document.uri);
            const session = current;
            if (session?.sent.has(uri)) {
                try {
                    unsync(session, uri);
                    fillSlots(session, uri);
                } catch (error) {
                    failed(session, error);
                }
            }
        }),
        vscode.workspace.onDidChangeConfiguration(event => {
            if (event.affectsConfiguration(SETTING)) refresh();
        }),
        vscode.workspace.onDidGrantWorkspaceTrust(refresh),
        vscode.commands.registerCommand("thirstyLang.restartSourceServer", refresh),
    );
    for (const document of vscode.workspace.textDocuments) opened(document);

    return async () => {
        if (stopped) return;
        stopped = true;
        for (const uri of timers.keys()) cancelTimer(uri);
        await retire();
    };
}

module.exports = { startSourceService };

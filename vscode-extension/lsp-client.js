"use strict";

const { spawn } = require("child_process");
const { dirname, isAbsolute } = require("path");
const { TextDecoder } = require("util");

const HEADER_LIMIT = 4096;
const MESSAGE_LIMIT = 8 * 1024 * 1024;
const utf8 = new TextDecoder("utf-8", { fatal: true });

class FrameReader {
    constructor() {
        this.buffer = Buffer.alloc(0);
        this.length = null;
    }

    push(chunk, emit) {
        this.buffer = Buffer.concat([this.buffer, chunk]);
        while (this.buffer.length) {
            if (this.length === null) {
                const boundary = this.buffer.indexOf("\r\n\r\n");
                if (boundary < 0) {
                    if (this.buffer.length >= HEADER_LIMIT) throw new Error("Oversized LSP header");
                    return;
                }
                if (boundary + 4 > HEADER_LIMIT) throw new Error("Oversized LSP header");
                for (const line of this.buffer.toString("latin1", 0, boundary).split("\r\n")) {
                    const separator = line.indexOf(":");
                    if (separator <= 0 || /[^\t\x20-\x7e]/u.test(line)) throw new Error("Invalid LSP header");
                    if (line.slice(0, separator).toLowerCase() === "content-length") {
                        const value = line.slice(separator + 1).trim();
                        if (this.length !== null || !/^\d{1,8}$/u.test(value)) {
                            throw new Error("Invalid LSP Content-Length");
                        }
                        this.length = Number(value);
                    }
                }
                if (this.length === null || this.length === 0 || this.length > MESSAGE_LIMIT) {
                    throw new Error("Invalid or oversized LSP message");
                }
                this.buffer = this.buffer.subarray(boundary + 4);
            }
            if (this.buffer.length < this.length) return;
            const message = JSON.parse(utf8.decode(this.buffer.subarray(0, this.length)));
            this.buffer = this.buffer.subarray(this.length);
            this.length = null;
            if (!message || typeof message !== "object" || Array.isArray(message) ||
                message.jsonrpc !== "2.0") throw new Error("Invalid LSP response");
            emit(message);
        }
    }
}

class SourceClient {
    constructor(executable, onNotification, onFailure) {
        if (!isAbsolute(executable)) throw new Error("The compiler path must be absolute");
        this.child = spawn(executable, ["lsp", "--language", "thirsty", "--stdio"], {
            cwd: dirname(executable),
            shell: false,
            windowsHide: true,
            stdio: ["pipe", "pipe", "pipe"],
        });
        this.onNotification = onNotification;
        this.onFailure = onFailure;
        this.reader = new FrameReader();
        this.pending = new Map();
        this.nextId = 1;
        this.initialized = false;
        this.closed = false;
        this.stopping = false;
        this.closedProcess = new Promise(resolve => {
            this.child.once("close", () => {
                this.finish(new Error("The Thirsty source server closed"));
                resolve();
            });
        });
        this.child.on("error", error => this.abort(error));
        this.child.stdin.on("error", error => this.abort(error));
        this.child.stderr.resume();
        this.child.stdout.on("data", chunk => {
            if (this.closed) return;
            try {
                this.reader.push(chunk, message => this.dispatch(message));
            } catch (error) {
                this.abort(error);
            }
        });
    }

    async initialize() {
        const result = await this.request("initialize", {
            processId: process.pid,
            rootUri: null,
            capabilities: {
                general: { positionEncodings: ["utf-16"] },
                textDocument: {
                    publishDiagnostics: { versionSupport: true },
                    documentSymbol: { hierarchicalDocumentSymbolSupport: true },
                },
            },
        });
        const capabilities = result?.capabilities;
        if (capabilities?.positionEncoding !== "utf-16" ||
            capabilities?.textDocumentSync?.change !== 1 ||
            capabilities?.documentSymbolProvider !== true) {
            throw new Error("The configured compiler does not provide Thirsty source LSP support");
        }
        if (this.stopping) throw new Error("The Thirsty source session was stopped");
        this.notify("initialized", {});
        this.initialized = true;
    }

    write(message) {
        if (this.closed || !this.child.stdin.writable) throw new Error("The Thirsty source server is unavailable");
        const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...message }), "utf8");
        if (body.length + this.child.stdin.writableLength > MESSAGE_LIMIT) {
            throw new Error("The Thirsty source server input limit was exceeded");
        }
        const header = Buffer.from(`Content-Length: ${body.length}\r\n\r\n`, "ascii");
        this.child.stdin.write(Buffer.concat([header, body]));
    }

    request(method, params, timeout = 15000) {
        return new Promise((resolve, reject) => {
            if (this.pending.size >= 64) {
                reject(new Error("Too many outstanding Thirsty source requests"));
                return;
            }
            const id = this.nextId++;
            const timer = setTimeout(() => {
                this.pending.delete(id);
                reject(new Error(`Thirsty source request timed out: ${method}`));
            }, timeout);
            this.pending.set(id, { resolve, reject, timer });
            try {
                this.write({ id, method, params });
            } catch (error) {
                this.pending.delete(id);
                clearTimeout(timer);
                reject(error);
            }
        });
    }

    notify(method, params) {
        this.write({ method, params });
    }

    dispatch(message) {
        const pending = this.pending.get(message.id);
        if (pending) {
            this.pending.delete(message.id);
            clearTimeout(pending.timer);
            if (Object.prototype.hasOwnProperty.call(message, "result")) pending.resolve(message.result);
            else pending.reject(new Error("The Thirsty source server rejected a request"));
        } else if (!Object.prototype.hasOwnProperty.call(message, "id") &&
            message.method === "textDocument/publishDiagnostics") {
            this.onNotification(message.params);
        }
    }

    finish(error) {
        if (this.closed) return;
        this.closed = true;
        for (const pending of this.pending.values()) {
            clearTimeout(pending.timer);
            pending.reject(error);
        }
        this.pending.clear();
        if (!this.stopping) this.onFailure(error);
    }

    abort(error) {
        this.finish(error);
        this.child.stdin.destroy();
        this.child.kill();
    }

    stop() {
        if (!this.stopPromise) this.stopPromise = this.shutdown();
        return this.stopPromise;
    }

    async shutdown() {
        this.stopping = true;
        try {
            if (this.initialized && !this.closed) {
                await this.request("shutdown", undefined, 2000);
                this.notify("exit");
            }
            this.child.stdin.end();
        } catch (error) {
            this.abort(error);
        }
        let timer;
        const deadline = new Promise(resolve => {
            timer = setTimeout(() => {
                this.abort(new Error("The Thirsty source server did not exit"));
                resolve();
            }, 2000);
        });
        try {
            await Promise.race([this.closedProcess, deadline]);
        } finally {
            clearTimeout(timer);
        }
    }
}

module.exports = { FrameReader, SourceClient };

"use strict";

// Run by the Cursor or VS Code extension test host with a clean profile.
const assert = require("assert/strict");
const fs = require("fs").promises;
const path = require("path");
const vscode = require("vscode");

async function until(check, description) {
    const deadline = Date.now() + 15000;
    do {
        const result = await check();
        if (result) return result;
        await new Promise(resolve => setTimeout(resolve, 150));
    } while (Date.now() < deadline);
    throw new Error(`Timed out waiting for ${description}`);
}

async function check() {
    const extension = vscode.extensions.getExtension("IAmSoThirsty.thirsty-lang-utf");
    assert.ok(extension, "The UTF extension must be installed");
    assert.equal(extension.packageJSON.version, "1.1.0");
    const compiler = process.env.THIRSTY_TEST_COMPILER;
    const root = process.env.THIRSTY_EDITOR_FIXTURES;
    assert.ok(compiler && path.isAbsolute(compiler));
    assert.ok(root && path.isAbsolute(root));
    assert.equal(vscode.workspace.isTrusted, true);
    const config = vscode.workspace.getConfiguration("thirstyLang");
    const target = vscode.ConfigurationTarget.Global;
    const oldPath = config.inspect("compilerPath").globalValue;
    assert.equal(oldPath, undefined);
    await fs.mkdir(root, { recursive: true });
    const broken = vscode.Uri.file(path.join(root, "readings.thirsty"));
    const fixture = 'type Count = Int\n' +
        'glass total() -> Count {\n    glass one() -> Int { return 1 }\n    return one()\n}\n' +
        'drink bad: Count = "🥤"\n';
    await fs.writeFile(broken.fsPath, fixture, "utf8");

    const document = await vscode.workspace.openTextDocument(broken);
    await vscode.window.showTextDocument(document);
    assert.equal(document.languageId, "thirsty-lang");
    await extension.activate();
    assert.equal(vscode.languages.getDiagnostics(broken).length, 0);

    try {
        await config.update("compilerPath", compiler, target);
        const diagnostic = await until(
            () => vscode.languages.getDiagnostics(broken).find(item =>
                item.source === "thirsty-lang" && /type mismatch/iu.test(item.message)),
            "the installed compiler diagnostic",
        );
        assert.equal(diagnostic.range.start.line, 5);
        const symbols = await until(async () => {
            const items = await vscode.commands.executeCommand("vscode.executeDocumentSymbolProvider", broken);
            return items?.some(item => item.name === "total") ? items : undefined;
        }, "the language server outline");
        assert.deepEqual(symbols.map(symbol => symbol.name), ["Count", "total", "bad"]);
        assert.deepEqual(symbols[1].children.map(symbol => symbol.name), ["one"]);

        const edit = new vscode.WorkspaceEdit();
        edit.replace(broken, new vscode.Range(5, 0, 5, document.lineAt(5).text.length), "drink recovered: Count = total()");
        assert.equal(await vscode.workspace.applyEdit(edit), true);
        await until(() => vscode.languages.getDiagnostics(broken).length === 0, "the cleared diagnostic");
        await until(async () => {
            const updated = await vscode.commands.executeCommand("vscode.executeDocumentSymbolProvider", broken);
            return updated?.some(item => item.name === "recovered");
        }, "the updated outline");

        await vscode.languages.setTextDocumentLanguage(document, "plaintext");
        assert.equal(vscode.languages.getDiagnostics(broken).length, 0);

        const admitted = [];
        for (let index = 0; index < 64; index++) {
            const file = vscode.Uri.file(path.join(root, `slot-${index}.thirsty`));
            await fs.writeFile(file.fsPath, "drink value = 1\n", "utf8");
            const open = await vscode.workspace.openTextDocument(file);
            await vscode.window.showTextDocument(open, { preview: false, preserveFocus: true });
            admitted.push(open);
        }
        assert.equal(admitted.filter(item => !item.isClosed && item.languageId === "thirsty-lang").length, 64);
        const waiting = vscode.Uri.file(path.join(root, "waiting.thirsty"));
        await fs.writeFile(waiting.fsPath, 'drink overflow: Int = "bad"\n', "utf8");
        const waitingDocument = await vscode.workspace.openTextDocument(waiting);
        await vscode.window.showTextDocument(waitingDocument, { preview: false, preserveFocus: true });
        await until(
            () => vscode.languages.getDiagnostics(waiting).some(item => item.message.includes("free Thirsty source document slot")),
            "the 65th document waiting for admission",
        );
        await vscode.languages.setTextDocumentLanguage(admitted[0], "plaintext");
        await until(
            () => vscode.languages.getDiagnostics(waiting).some(item => /type mismatch/iu.test(item.message)),
            "automatic admission after a document slot frees",
        );
    } finally {
        await config.update("compilerPath", oldPath, target);
    }

    return {
        editor: vscode.env.appName, version: vscode.version,
        diagnostic: "passed", outline: "passed", documentCapacity: "passed",
    };
}

async function run() {
    const result = process.env.THIRSTY_EDITOR_RESULT;
    assert.ok(result && path.isAbsolute(result));
    try {
        await fs.writeFile(result, JSON.stringify(await check(), null, 2) + "\n", "utf8");
    } catch (error) {
        await fs.writeFile(result, JSON.stringify({ error: error.stack }, null, 2) + "\n", "utf8");
        throw error;
    }
}

module.exports = { run };

# UTF for VS Code

Language modes, shared TextMate syntax highlighting, and basic editing settings for the Universal Thirsty Family. Thirsty-Lang and Thirst of Gods also include source snippets.

## Language modes

| Language | Editor ID | File extensions |
|---|---|---|
| Thirsty-Lang | `thirsty-lang` | `.thirsty`, `.thirstyplus`, `.thirstyplusplus` |
| Thirst of Gods | `thirst-of-gods` | `.thirstofgods`, `.tog` |
| T.A.R.L. | `tarl` | `.tarl` |
| Shadow Thirst | `shadow-thirst` | `.shadow` |
| TSCG | `tscg` | `.tscg` |
| TSCG-B | `tscg-b` | `.tscgb` |

Local `.tscgb` files open in the read-only **TSCG-B Frame** viewer. It previews one version 1 UTF-8 frame with zero flags after verifying its CRC32 and SHA-256. Reopen the file to refresh the preview after an external change. Use the `tscg-b` CLI for stream decoding.

## Use from the development checkout

From the repository root, launch a VS Code Extension Development Host. The extension requires VS Code 1.60 or later.

```sh
code --extensionDevelopmentPath "$PWD/vscode-extension" .
```

In that window, open `src/utf/examples/hello.thirsty` and check that the status bar shows **Thirsty-Lang**. Open `src/utf/examples/hello.tarl` to see the **T.A.R.L.** language mode.

## Live source diagnostics and outline

Install a Thirsty-Lang build with source LSP support, then set
`thirstyLang.compilerPath` in Cursor or VS Code **User** settings to the
absolute path to `thirsty.exe` on Windows or `thirsty` on Linux or macOS.
Open a Thirsty-Lang document in a trusted workspace. The extension uses
the compiler to populate Problems and the document outline as you edit.
The server checks up to 64 open source buffers at once. Waiting buffers
are checked automatically when a slot becomes available.
Use **UTF: Restart Thirsty Source Server** after replacing the compiler.

The extension checks open source buffers. The [Thirsty-Lang CLI](../README.md#quick-start)
checks complete dependency closures and runs programs. The `tarl-lsp` executable
serves TARL policy files.

See the [language specification](../docs/LANGUAGE_SPEC.md) for current syntax and the [shield guide](../docs/DEFENSIVE_COMPARTMENTS.md) for the authority required by a shield snippet.

## License

[MIT](LICENSE)

# ARTIN editor integration (v1.0.0)

The dependency-free language server uses JSON-RPC over standard input/output, launched with `artin lsp`. It supports LSP initialize/shutdown, full document synchronization, publishDiagnostics, completion, definition, hover and document symbols. Diagnostics check syntax and conservatively identifiable primitive type errors without executing programs. Completion suggests keywords, builtins and identifiers in the current document, distinguishing declaration kinds. F12 can navigate to a unique same-file lexical declaration; hover provides its kind and source line; the Outline view lists declarations. Ambiguous duplicate declarations intentionally produce no definition. It is not a full scope-aware or import-aware analyzer.

## VS Code

On Windows use `install-windows.cmd` after building ARTIN, or install the local extension directory into your VS Code extensions folder. Restart VS Code and open an ARTIN source file in a trusted workspace.

If ARTIN is installed on PATH, no configuration is needed. Otherwise, configure machine/user settings:

```json
{
  "artin.serverPath": "C:\\path\\to\\artin.exe",
  "artin.serverArgs": []
}
```

For source use, set `artin.serverPath` to your Python interpreter executable and `artin.serverArgs` to an array containing the absolute path to `artin.py`. Then reload the VS Code window.

Use Ctrl+Space to request completions. Diagnostics appear as editor squiggles and in the Problems panel. The ARTIN Language Server output channel reports startup problems. The extension launches a local executable without invoking a shell and is disabled in untrusted workspaces. No npm dependencies or marketplace publication are required.

This release does not yet implement cross-file symbol resolution, full scope-aware navigation, rich API documentation, formatting, semantic completion or an integrated graphical debugger. The editor client itself requires testing in a running VS Code instance.

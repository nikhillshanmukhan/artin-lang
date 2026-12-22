'use strict';
const vscode = require('vscode');
const { spawn } = require('child_process');

function activate(context) {
    const diagnostics = vscode.languages.createDiagnosticCollection('artin');
    const log = vscode.window.createOutputChannel('ARTIN Language Server');
    context.subscriptions.push(diagnostics, log);
    const cfg = vscode.workspace.getConfiguration('artin');
    const command = cfg.get('serverPath', 'artin');
    const args = cfg.get('serverArgs', []);
    const child = spawn(command, [...args, 'lsp'], { windowsHide: true, shell: false });
    let sequence = 0, buffer = Buffer.alloc(0), ready = false, closed = false;
    const pending = new Map();
    const opened = new Set();
    function send(message) {
        if (closed || child.stdin.destroyed) return;
        const payload = Buffer.from(JSON.stringify({ jsonrpc: '2.0', ...message }), 'utf8');
        child.stdin.write(Buffer.concat([Buffer.from('Content-Length: ' + payload.length + '\r\n\r\n'), payload]));
    }
    function request(method, params) {
        if (closed) return Promise.resolve(null);
        const id = ++sequence;
        return new Promise(resolve => {
            const timer = setTimeout(() => { pending.delete(id); resolve(null); }, 10000);
            pending.set(id, { resolve, timer });
            send({ id, method, params });
        });
    }
    function notify(method, params) { send({ method, params }); }
    function receive(msg) {
        if (msg.id !== undefined && pending.has(msg.id)) {
            const item = pending.get(msg.id); pending.delete(msg.id);
            clearTimeout(item.timer); item.resolve(msg.result ?? null);
        }
        if (msg.method === 'textDocument/publishDiagnostics') {
            const p = msg.params;
            const uri = vscode.Uri.parse(p.uri);
            const document = vscode.workspace.textDocuments.find(d => d.uri.toString() === p.uri);
            if (!document || (p.version !== undefined && p.version !== null && p.version !== document.version)) return;
            diagnostics.set(uri, p.diagnostics.map(d => {
                const r = d.range;
                const diagnostic = new vscode.Diagnostic(new vscode.Range(r.start.line, r.start.character,
                    r.end.line, r.end.character), d.message, vscode.DiagnosticSeverity.Error);
                diagnostic.source = 'ARTIN'; return diagnostic;
            }));
        }
    }
    function close() {
        if (closed) return;
        closed = true; ready = false; diagnostics.clear(); opened.clear();
        for (const item of pending.values()) { clearTimeout(item.timer); item.resolve(null); }
        pending.clear();
    }
    child.stdout.on('data', chunk => {
        buffer = Buffer.concat([buffer, chunk]);
        while (true) {
            const headerEnd = buffer.indexOf('\r\n\r\n');
            if (headerEnd < 0) {
                if (buffer.length > 8192) { log.appendLine('Invalid server header'); child.kill(); }
                return;
            }
            const match = /Content-Length:\s*(\d+)/i.exec(buffer.subarray(0, headerEnd).toString('ascii'));
            if (!match || Number(match[1]) > 8 * 1024 * 1024) { log.appendLine('Invalid server message'); child.kill(); return; }
            const end = headerEnd + 4 + Number(match[1]);
            if (buffer.length < end) return;
            try { receive(JSON.parse(buffer.subarray(headerEnd + 4, end).toString('utf8'))); }
            catch (error) { log.appendLine(String(error)); }
            buffer = buffer.subarray(end);
        }
    });
    child.stderr.on('data', bytes => log.append(bytes.toString()));
    child.stdin.on('error', error => { log.appendLine(String(error)); close(); });
    child.on('error', error => {
        log.appendLine(String(error)); close();
        vscode.window.showWarningMessage('ARTIN language server could not start. Install ARTIN or configure artin.serverPath.');
    });
    child.on('exit', () => { log.appendLine('ARTIN language server exited.'); close(); });
    const isArtin = d => d.languageId === 'artin';
    function open(d) {
        if (!ready || !isArtin(d) || opened.has(d.uri.toString())) return;
        opened.add(d.uri.toString());
        notify('textDocument/didOpen', { textDocument: { uri: d.uri.toString(), languageId: 'artin', version: d.version, text: d.getText() } });
    }
    context.subscriptions.push(vscode.workspace.onDidOpenTextDocument(open));
    context.subscriptions.push(vscode.workspace.onDidChangeTextDocument(e => {
        const d = e.document;
        if (!ready || !isArtin(d)) return;
        if (!opened.has(d.uri.toString())) { open(d); return; }
        notify('textDocument/didChange', { textDocument: { uri: d.uri.toString(), version: d.version },
            contentChanges: [{ text: d.getText() }] });
    }));
    context.subscriptions.push(vscode.workspace.onDidCloseTextDocument(d => {
        if (opened.delete(d.uri.toString())) notify('textDocument/didClose', { textDocument: { uri: d.uri.toString() } });
        diagnostics.delete(d.uri);
    }));
    const kinds = { 3: vscode.CompletionItemKind.Function, 6: vscode.CompletionItemKind.Variable, 7: vscode.CompletionItemKind.Class, 9: vscode.CompletionItemKind.Module, 14: vscode.CompletionItemKind.Keyword, 21: vscode.CompletionItemKind.Constant };
    context.subscriptions.push(vscode.languages.registerCompletionItemProvider({language: 'artin'}, {
        async provideCompletionItems(document, position) {
            if (!ready) return [];
            open(document);
            const response = await request('textDocument/completion', { textDocument: { uri: document.uri.toString() },
                position: { line: position.line, character: position.character } });
            return (response?.items || []).map(item => new vscode.CompletionItem(item.label, kinds[item.kind] ?? vscode.CompletionItemKind.Text));
        }
    }));
    const range = r => new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
    const positionParams = (document, position) => ({ textDocument: { uri: document.uri.toString() },
        position: { line: position.line, character: position.character } });
    context.subscriptions.push(vscode.languages.registerDefinitionProvider({language:'artin'}, {
        async provideDefinition(document, position) {
            if (!ready) return null;
            open(document);
            const result = await request('textDocument/definition', positionParams(document, position));
            return result ? new vscode.Location(vscode.Uri.parse(result.uri), range(result.range)) : null;
        }
    }));
    context.subscriptions.push(vscode.languages.registerHoverProvider({language:'artin'}, {
        async provideHover(document, position) {
            if (!ready) return null;
            open(document);
            const result = await request('textDocument/hover', positionParams(document, position));
            return result?.contents ? new vscode.Hover(result.contents.value) : null;
        }
    }));
    const symbolKinds = { 2:vscode.SymbolKind.Module, 5:vscode.SymbolKind.Class, 12:vscode.SymbolKind.Function,
        13:vscode.SymbolKind.Variable, 14:vscode.SymbolKind.Constant };
    context.subscriptions.push(vscode.languages.registerDocumentSymbolProvider({language:'artin'}, {
        async provideDocumentSymbols(document) {
            if (!ready) return [];
            open(document);
            const result = await request('textDocument/documentSymbol', {textDocument:{uri:document.uri.toString()}});
            return (result || []).map(item => new vscode.DocumentSymbol(item.name,'',symbolKinds[item.kind] ?? vscode.SymbolKind.Variable,
                range(item.range),range(item.selectionRange)));
        }
    }));
    request('initialize', { processId: process.pid, capabilities: {}, rootUri: null }).then(result => {
        if (!result || closed) return;
        ready = true; notify('initialized', {});
        vscode.workspace.textDocuments.forEach(open);
        log.appendLine('ARTIN language server ready.');
    });
    context.subscriptions.push({ dispose() {
        if (!closed) {
            send({ id: ++sequence, method: 'shutdown', params: null });
            notify('exit', {});
            child.stdin.end();
            setTimeout(() => { if (child.exitCode === null) child.kill(); }, 500);
        }
        close();
    }});
}
function deactivate() {}
module.exports = { activate, deactivate };

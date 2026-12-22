"""Dependency-free, stdio Language Server Protocol server for ARTIN source."""
import json
import re

MAX_MESSAGE = 8 * 1024 * 1024
BUILTINS = "text num abs sqrt length round type is_instance pop contains sort input int append keys range upper lower trim split join replace read_file write_file".split()


def read_message(reader):
    headers = {}
    header_bytes = 0
    while True:
        line = reader.readline(8192)
        if not line:
            return None
        header_bytes += len(line)
        if header_bytes > 8192:
            raise ValueError("LSP header too large")
        if line in (b"\r\n", b"\n"):
            break
        name, sep, value = line.partition(b":")
        if not sep:
            raise ValueError("invalid LSP header")
        headers[name.lower().strip()] = value.strip()
    size = int(headers.get(b"content-length", b"-1"))
    if not 0 <= size <= MAX_MESSAGE:
        raise ValueError("invalid LSP content length")
    payload = reader.read(size)
    if len(payload) != size:
        raise ValueError("truncated LSP message")
    return json.loads(payload.decode("utf-8"))


def write_message(writer, message):
    raw = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    writer.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
    writer.flush()


class LanguageServer:
    def __init__(self, writer, compiler, lexer, keywords):
        self.writer, self.compiler, self.lexer = writer, compiler, lexer
        self.keywords = set(keywords)
        self.documents = {}
        self.stopped = False
        self.shutdown = False

    def send(self, **message):
        write_message(self.writer, {"jsonrpc":"2.0", **message})

    def diagnostics(self, uri):
        source, version = self.documents[uri]
        items = []
        try:
            self.compiler(source, check_types=True)
        except Exception as error:
            # Compiler errors are reported as diagnostics, never executed.
            message = str(error)
            match = re.search(r"line (\d+)(?:, column (\d+))?", message)
            lines = source.split("\n")
            line = min(len(lines)-1,max(0,int(match[1])-1)) if match else 0
            raw_col = int(match[2])-1 if match and match[2] else 0
            col = len(lines[line][:max(0,raw_col)].encode("utf-16-le",errors="surrogatepass"))//2
            end = len(lines[line].encode("utf-16-le",errors="surrogatepass"))//2
            items.append({"range":{"start":{"line":line,"character":col},
                                   "end":{"line":line,"character":min(end,col+1) if match and match[2] else end}},
                          "severity":1,"source":"ARTIN","message":message})
        self.send(method="textDocument/publishDiagnostics",params={"uri":uri,"version":version,"diagnostics":items})

    @staticmethod
    def utf16(value):
        return len(value.encode("utf-16-le",errors="surrogatepass"))//2

    def token_range(self,source,token):
        lines=source if isinstance(source,list) else source.split("\n")
        line=token.line-1
        start=self.utf16(lines[line][:token.col-1])
        end=start+self.utf16(str(token.value))
        return {"start":{"line":line,"character":start},"end":{"line":line,"character":end}}

    def symbols(self,uri):
        source=self.documents.get(uri,("",None))[0]
        try: tokens=self.lexer(source)
        except Exception: return []
        found=[]
        lines=source.split("\n")
        # Lexical outline only; do not guess the target of duplicate declarations.
        for i,t in enumerate(tokens[:-1]):
            next_token=tokens[i+1]
            if t.kind in ("let","const","fun","class","as","for") and next_token.kind=="name":
                kind={"fun":12,"class":5,"const":14,"as":2}.get(t.kind,13)
                token=next_token
            elif t.kind=="name" and next_token.kind=="=" and (i==0 or tokens[i-1].kind=="newline"):
                token=t; kind=13
            else: continue
            location=self.token_range(lines,token)
            found.append({"name":token.value,"kind":kind,"range":location,"selectionRange":location})
        return found

    def symbol_at(self,uri,position):
        source=self.documents.get(uri,("",None))[0]
        try: tokens=self.lexer(source)
        except Exception: return None
        line,character=position["line"],position["character"]
        for token in tokens:
            if token.line-1!=line or (token.kind!="name" and token.kind not in self.keywords): continue
            r=self.token_range(source,token)
            if r["start"]["line"]==line and r["start"]["character"]<=character<r["end"]["character"]:
                return token.value
        return None

    def definition(self,uri,position):
        name=self.symbol_at(uri,position)
        matches=[s for s in self.symbols(uri) if s["name"]==name]
        if len(matches)!=1: return None
        return {"uri":uri,"range":matches[0]["selectionRange"]}

    def hover(self,uri,position):
        name=self.symbol_at(uri,position)
        if not name: return None
        if name in self.keywords: text=f"ARTIN keyword: {name}"
        elif name in BUILTINS: text=f"ARTIN built-in function: {name}"
        else:
            matches=[s for s in self.symbols(uri) if s["name"]==name]
            if len(matches)!=1: return None
            symbol=matches[0]
            kind={12:"function",5:"class",14:"constant",2:"module alias"}.get(symbol["kind"],"variable")
            text=f"ARTIN {kind}: {name} (line {symbol['range']['start']['line']+1})"
        return {"contents":{"kind":"plaintext","value":text}}

    def completion(self, uri):
        words = {word:14 for word in self.keywords}
        words.update({word:3 for word in BUILTINS})
        for item in self.symbols(uri):
            words[item["name"]]={12:3,5:7,14:21,2:9}.get(item["kind"],6)
        source = self.documents.get(uri,("",None))[0]
        try:
            tokens = self.lexer(source)
            words.update({t.value:6 for t in tokens if t.kind=="name" and t.value not in words})
        except Exception:
            # Complete partial documents too, without parsing/executing them.
            for word in re.findall(r"[A-Za-z_][A-Za-z_0-9]*", source):
                words.setdefault(word,6)
        return {"isIncomplete":False,"items":[{"label":word,"kind":kind} for word,kind in sorted(words.items())][:1000]}

    def handle(self, message):
        if not isinstance(message,dict):
            return
        method, params = message.get("method"), message.get("params") or {}
        identifier = message.get("id")
        result = None
        if method=="initialize":
            result={"capabilities":{"textDocumentSync":{"openClose":True,"change":1},
                                    "completionProvider":{"resolveProvider":False},"definitionProvider":True,
                                    "hoverProvider":True,"documentSymbolProvider":True},
                    "serverInfo":{"name":"ARTIN Language Server","version":"1.0.0"}}
        elif method=="shutdown":
            self.shutdown=True
        elif method=="exit":
            self.stopped=True
        elif self.shutdown:
            if "id" in message: self.send(id=identifier,error={"code":-32600,"message":"server is shut down"})
            return
        elif method=="textDocument/didOpen":
            doc=params["textDocument"]
            self.documents[doc["uri"]]=(doc["text"],doc.get("version"))
            self.diagnostics(doc["uri"])
        elif method=="textDocument/didChange":
            doc=params["textDocument"]
            changes=params.get("contentChanges",[])
            if changes:
                self.documents[doc["uri"]]=(changes[-1]["text"],doc.get("version"))
                self.diagnostics(doc["uri"])
        elif method=="textDocument/didClose":
            uri=params["textDocument"]["uri"]
            self.documents.pop(uri,None)
            self.send(method="textDocument/publishDiagnostics",params={"uri":uri,"diagnostics":[]})
        elif method=="textDocument/completion":
            result=self.completion(params["textDocument"]["uri"])
        elif method=="textDocument/definition":
            result=self.definition(params["textDocument"]["uri"],params["position"])
        elif method=="textDocument/hover":
            result=self.hover(params["textDocument"]["uri"],params["position"])
        elif method=="textDocument/documentSymbol":
            result=self.symbols(params["textDocument"]["uri"])
        elif method not in ("initialized","$/cancelRequest","workspace/didChangeConfiguration"):
            if "id" in message:
                self.send(id=identifier,error={"code":-32601,"message":"method not supported"})
            return
        if "id" in message:
            self.send(id=identifier,result=result)


def serve(reader,writer,compiler,lexer,keywords):
    server=LanguageServer(writer,compiler,lexer,keywords)
    while not server.stopped:
        try:
            message=read_message(reader)
        except (ValueError,UnicodeError):
            return 1
        if message is None: break
        try:
            server.handle(message)
        except (KeyError,TypeError,ValueError) as error:
            if isinstance(message,dict) and "id" in message:
                server.send(id=message["id"],error={"code":-32602,"message":str(error)})
    return 0 if server.shutdown or not server.stopped else 1

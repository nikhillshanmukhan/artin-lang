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

    def completion(self, uri):
        words = {word:14 for word in self.keywords}
        words.update({word:3 for word in BUILTINS})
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
                                    "completionProvider":{"resolveProvider":False}},
                    "serverInfo":{"name":"ARTIN Language Server","version":"0.8.0"}}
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

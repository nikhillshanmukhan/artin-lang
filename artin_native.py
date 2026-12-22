"""Experimental native backend for a statically checked integer/boolean subset."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


class NativeError(ValueError):
    pass


PRELUDE = r'''
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <limits.h>
static uint64_t remaining = UINT64_C(@STEPS@);
static void fail(int line, const char *message) {
    fprintf(stderr, "ARTIN native error: line %d: %s\n", line, message);
    exit(1);
}
static void tick(int line) {
    if (!remaining) fail(line, "execution step limit exceeded");
    --remaining;
}
static int64_t add(int64_t a, int64_t b, int l) {
    if ((b > 0 && a > INT64_MAX-b) || (b < 0 && a < INT64_MIN-b)) fail(l,"integer overflow");
    return a+b;
}
static int64_t sub(int64_t a, int64_t b, int l) {
    if ((b < 0 && a > INT64_MAX+b) || (b > 0 && a < INT64_MIN+b)) fail(l,"integer overflow");
    return a-b;
}
static int64_t mul(int64_t a, int64_t b, int l) {
    if (a > 0 ? (b > 0 ? a > INT64_MAX/b : b < INT64_MIN/a)
              : (a < 0 ? (b > 0 ? a < INT64_MIN/b : b < 0 && a < INT64_MAX/b) : 0))
        fail(l,"integer overflow");
    return a*b;
}
static int64_t mod(int64_t a, int64_t b, int l) {
    if (!b) fail(l,"modulo by zero");
    if (a == INT64_MIN && b == -1) return 0;
    int64_t r = a % b;
    return r && ((r < 0) != (b < 0)) ? r+b : r;
}
static int64_t count(int64_t n, int l) {
    if (n < 0) fail(l,"repeat count cannot be negative");
    return n;
}
'''


class CEmitter:
    def __init__(self):
        self.lines = []
        self.scopes = [{}]
        self.serial = 0

    def error(self, line, message):
        raise NativeError(f"line {line}: {message}")

    def emit(self, s):
        self.lines.append("    " * len(self.scopes) + s)

    def fresh(self):
        self.serial += 1
        return f"v{self.serial}"

    def lookup(self, name):
        return next((scope[name] for scope in reversed(self.scopes) if name in scope), None)

    def require(self, actual, expected, line):
        if actual != expected:
            self.error(line, f"native backend expects {expected}, got {actual}")

    def expr(self, node):
        tag, line, *a = node
        if tag == "literal":
            v = a[0]
            if type(v) is bool:
                return ("boolean", str(int(v)))
            if type(v) is int and 0 <= v <= (1 << 63)-1:
                return ("integer", f"INT64_C({v})")
            self.error(line, "native arithmetic supports signed 64-bit integers and booleans")
        if tag == "name":
            entry = self.lookup(a[0])
            if entry is None:
                self.error(line, f"undefined native variable '{a[0]}'")
            return entry[:2]
        if tag == "unary":
            if a[0] == "-" and a[1][0] == "literal" and type(a[1][2]) is int and a[1][2] == 1 << 63:
                return "integer", "INT64_MIN"
            typ, v = self.expr(a[1])
            self.require(typ, "boolean" if a[0] == "not" else "integer", line)
            return typ, {"not":f"(!({v}))", "+":v, "-":f"sub(0,{v},{line})"}[a[0]]
        if tag == "binary":
            op = a[0]
            lt, l = self.expr(a[1])
            rt, r = self.expr(a[2])
            if op in ("and","or"):
                self.require(lt,"boolean",line)
                self.require(rt,"boolean",line)
                return "boolean", f"(({l}) {'&&' if op == 'and' else '||'} ({r}))"
            if op in ("==","!="):
                if lt != rt:
                    self.error(line,"native equality requires matching types")
                return "boolean", f"(({l}) {op} ({r}))"
            self.require(lt,"integer",line)
            self.require(rt,"integer",line)
            if op in ("<",">","<=",">="):
                return "boolean", f"(({l}) {op} ({r}))"
            if op in ("+","-","*","%"):
                func = {"+":"add","-":"sub","*":"mul","%":"mod"}[op]
                return "integer", f"{func}({l},{r},{line})"
        self.error(line, f"unsupported native expression '{tag}'")

    def block(self, nodes):
        self.scopes.append({})
        for node in nodes:
            self.statement(node)
        self.scopes.pop()

    def statement(self, node):
        tag, line, *a = node
        self.emit(f"tick({line});")
        if tag in ("assign","declare"):
            if tag == "declare":
                name, annotation, constant, value = a
                if name in self.scopes[-1]:
                    self.error(line, f"duplicate variable '{name}'")
                existing = None
            else:
                name, value = a
                annotation, constant = None, False
                existing = self.lookup(name)
            typ, v = self.expr(value)
            if annotation is not None:
                self.require(typ,annotation,line)
            if existing:
                self.require(typ,existing[0],line)
                if existing[2]:
                    self.error(line,f"cannot assign to constant '{name}'")
                self.emit(f"{existing[1]} = {v};")
            else:
                var = self.fresh()
                self.scopes[-1][name] = (typ,var,constant)
                self.emit(f"{'const ' if constant else ''}int64_t {var} = {v};")
        elif tag == "show":
            if a[0][0] == "literal" and type(a[0][2]) is str:
                # Byte escapes avoid source encoding and format-string injection.
                raw = a[0][2].encode("utf-8")
                escaped = "".join(f"\\{byte:03o}" for byte in raw)
                self.emit(f'fwrite("{escaped}", 1, {len(raw)}, stdout); putchar(10);')
            else:
                typ, v = self.expr(a[0])
                self.emit(f'puts(({v}) ? "true" : "false");' if typ == "boolean" else
                          f'printf("%" PRId64 "\\n", (int64_t)({v}));')
        elif tag == "if":
            typ, cond = self.expr(a[0])
            self.require(typ,"boolean",line)
            self.emit(f"if ({cond}) {{")
            self.block(a[1])
            self.emit("} else {")
            self.block(a[2])
            self.emit("}")
        elif tag == "while":
            typ, cond = self.expr(a[0])
            self.require(typ,"boolean",line)
            self.emit(f"while ({cond}) {{")
            self.emit(f"    tick({line});")
            self.block(a[1])
            self.emit("}")
        elif tag == "repeat":
            typ, n = self.expr(a[0])
            self.require(typ,"integer",line)
            var = self.fresh()
            self.emit(f"for (int64_t {var} = count({n},{line}); {var} > 0; --{var}) {{")
            self.emit(f"    tick({line});")
            self.block(a[1])
            self.emit("}")
        elif tag in ("break","continue"):
            self.emit(f"{tag};")
        else:
            self.error(line, f"unsupported native statement '{tag}'")

    def generate(self, tree, max_steps):
        if not 1 <= max_steps <= (1 << 64)-1:
            raise NativeError("native max steps must fit an unsigned 64-bit integer")
        for node in tree:
            self.statement(node)
        return PRELUDE.replace("@STEPS@",str(max_steps)) + "\nint main(void) {\n" + "\n".join(self.lines) + "\n    return 0;\n}\n"


def build_native(tree, target, *, compiler=None, emit_c=False, max_steps=1000000):
    target = Path(target).resolve()
    source = CEmitter().generate(tree, max_steps)
    if emit_c:
        target.write_text(source, encoding="utf-8")
        return target
    executable = shutil.which(compiler) if compiler else next((p for name in ("cc","gcc","clang") if (p := shutil.which(name))), None)
    if not executable:
        raise NativeError("C compiler not found; install GCC or Clang, or use --emit-c")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        c_path = Path(folder) / "program.c"
        output_path = Path(folder) / ("program.exe" if os.name == "nt" else "program")
        c_path.write_text(source, encoding="utf-8")
        try:
            result = subprocess.run([executable, "-std=c99", "-O2", str(c_path), "-o", str(output_path)],
                                    capture_output=True, text=True, errors="replace", timeout=120)
        except subprocess.TimeoutExpired:
            raise NativeError("C compiler timed out") from None
        if result.returncode:
            raise NativeError(f"C compiler failed: {result.stderr.strip()[:4000]}")
        os.replace(output_path, target)
    return target

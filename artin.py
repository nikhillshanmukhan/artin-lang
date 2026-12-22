"""ARTIN 0.2.0 — a standalone, dependency-free tree-walking interpreter."""
import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.2.0"


class ArtinError(Exception):
    pass


class IncompleteBlock(ArtinError):
    pass


@dataclass
class Token:
    kind: str
    value: object
    line: int
    col: int


KEYWORDS = set("let show if else end repeat times while fun return true false null and or not for in import as".split())
PATTERN = re.compile(
    r'(?P<comment>\#[^\n]*)|(?P<space>[ \t\r]+)|(?P<newline>\n)|'
    r'(?P<number>[0-9]+(?:\.[0-9]+)?)|(?P<string>"(?:[^"\\\n]|\\.)*")|'
    r'(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<op>==|!=|<=|>=|[+\-*/%<>=(),\[\]{}:.])'
)


def lex(source):
    tokens, pos, line, col = [], 0, 1, 1
    while pos < len(source):
        match = PATTERN.match(source, pos)
        if not match:
            raise ArtinError(f"line {line}, column {col}: unexpected character {source[pos]!r}")
        kind, raw = match.lastgroup, match.group()
        if kind == "newline":
            tokens.append(Token("newline", raw, line, col))
            line, col = line + 1, 0
        elif kind not in ("space", "comment"):
            value = raw
            if kind == "number":
                try:
                    value = float(raw) if "." in raw else int(raw)
                except ValueError:
                    raise ArtinError(f"line {line}, column {col}: invalid numeric literal") from None
            elif kind == "string":
                import json
                try:
                    value = json.loads(raw)
                except ValueError:
                    raise ArtinError(f"line {line}, column {col}: invalid string escape") from None
            elif kind == "op" or (kind == "name" and raw in KEYWORDS):
                kind = raw
            tokens.append(Token(kind, value, line, col))
        pos += len(raw)
        col += len(raw)
    tokens += [Token("newline", "\n", line, col), Token("eof", "", line, col)]
    return tokens


# Every syntax tree node is a tuple beginning with its tag and source line.
class Parser:
    def __init__(self, tokens):
        self.tokens, self.pos, self.function_depth = tokens, 0, 0

    def peek(self):
        return self.tokens[self.pos]

    def accept(self, kind):
        if self.peek().kind == kind:
            token = self.peek()
            self.pos += 1
            return token
        return None

    def expect(self, kind):
        token = self.accept(kind)
        if token is None:
            t = self.peek()
            raise ArtinError(f"line {t.line}, column {t.col}: expected {kind}, found {t.kind}")
        return token

    def block(self, stops=("eof",)):
        body = []
        while self.accept("newline"):
            pass
        while self.peek().kind not in stops:
            if self.peek().kind == "eof":
                t = self.peek()
                raise IncompleteBlock(f"line {t.line}: expected end, found eof")
            body.append(self.statement())
            self.expect("newline")
            while self.accept("newline"):
                pass
        return body

    def nested(self, stops):
        self.expect("newline")
        return self.block(stops)

    def statement(self):
        t = self.peek()
        line = t.line
        if self.accept("let"):
            name = self.expect("name").value
            self.expect("=")
            return ("let", line, name, self.expr())
        if self.accept("show"):
            return ("show", line, self.expr())
        if self.accept("if"):
            cond = self.expr()
            yes = self.nested(("else", "end"))
            no = self.nested(("end",)) if self.accept("else") else []
            self.expect("end")
            return ("if", line, cond, yes, no)
        if self.accept("repeat"):
            count = self.expr()
            self.expect("times")
            body = self.nested(("end",))
            self.expect("end")
            return ("repeat", line, count, body)
        if self.accept("for"):
            name = self.expect("name").value
            self.expect("in")
            iterable = self.expr()
            body = self.nested(("end",))
            self.expect("end")
            return ("for", line, name, iterable, body)
        if self.accept("import"):
            file = self.expect("string").value
            self.expect("as")
            alias = self.expect("name").value
            return ("import", line, file, alias)
        if self.accept("while"):
            cond = self.expr()
            body = self.nested(("end",))
            self.expect("end")
            return ("while", line, cond, body)
        if self.accept("fun"):
            name = self.expect("name").value
            self.expect("(")
            params = []
            if self.peek().kind != ")":
                params.append(self.expect("name").value)
                while self.accept(","):
                    params.append(self.expect("name").value)
            if len(params) != len(set(params)):
                raise ArtinError(f"line {line}: duplicate function parameter")
            self.expect(")")
            self.function_depth += 1
            try:
                body = self.nested(("end",))
            finally:
                self.function_depth -= 1
            self.expect("end")
            return ("fun", line, name, params, body)
        if self.accept("return"):
            if self.function_depth == 0:
                raise ArtinError(f"line {line}: return outside a function")
            return ("return", line, self.expr())
        if t.kind == "name" and self.tokens[self.pos + 1].kind == "=":
            self.pos += 2
            return ("assign", line, t.value, self.expr())
        value = self.expr()
        if value[0] == "index" and self.accept("="):
            return ("setindex", line, value[2], value[3], self.expr())
        if value[0] != "call":
            raise ArtinError(f"line {line}: expected a statement")
        return ("expr", line, value)

    PRECEDENCE = {"or": 1, "and": 2, "==": 3, "!=": 3, "<": 4, ">": 4,
                  "<=": 4, ">=": 4, "+": 5, "-": 5, "*": 6, "/": 6, "%": 6}

    def expr(self, minimum=1):
        t = self.peek()
        self.pos += 1
        if t.kind in ("-", "+", "not"):
            left = ("unary", t.line, t.kind, self.expr(3 if t.kind == "not" else 7))
        elif t.kind in ("number", "string"):
            left = ("literal", t.line, t.value)
        elif t.kind in ("true", "false", "null"):
            left = ("literal", t.line, {"true": True, "false": False, "null": None}[t.kind])
        elif t.kind == "name":
            left = ("name", t.line, t.value)
        elif t.kind == "[":
            entries = []
            if self.peek().kind != "]":
                entries.append(self.expr())
                while self.accept(","):
                    if self.peek().kind == "]":
                        break
                    entries.append(self.expr())
            self.expect("]")
            left = ("list", t.line, entries)
        elif t.kind == "{":
            entries = []
            if self.peek().kind != "}":
                while True:
                    key = self.expr()
                    self.expect(":")
                    entries.append((key, self.expr()))
                    if not self.accept(",") or self.peek().kind == "}":
                        break
            self.expect("}")
            left = ("dict", t.line, entries)
        elif t.kind == "(":
            left = self.expr()
            self.expect(")")
        else:
            raise ArtinError(f"line {t.line}, column {t.col}: expected expression, found {t.kind}")
        while True:
            if self.accept("("):
                args = []
                if self.peek().kind != ")":
                    args.append(self.expr())
                    while self.accept(","):
                        args.append(self.expr())
                self.expect(")")
                left = ("call", t.line, left, args)
            elif self.accept("["):
                key = self.expr()
                self.expect("]")
                left = ("index", t.line, left, key)
            elif self.accept("."):
                key = self.expect("name").value
                left = ("member", t.line, left, key)
            else:
                break
        while self.PRECEDENCE.get(self.peek().kind, 0) >= minimum:
            op = self.peek()
            self.pos += 1
            right = self.expr(self.PRECEDENCE[op.kind] + 1)
            left = ("binary", op.line, op.kind, left, right)
        return left


class Scope:
    def __init__(self, parent=None, source=None):
        self.parent, self.values = parent, {}
        self.source = source if source is not None else (parent.source if parent else None)

    def find(self, name):
        if name in self.values:
            return self
        return self.parent.find(name) if self.parent else None

    def get(self, name):
        scope = self.find(name)
        if scope is None:
            raise ArtinError(f"undefined name '{name}'")
        return scope.values[name]

    def declare(self, name, value):
        if name in self.values:
            raise ArtinError(f"'{name}' is already declared in this scope")
        self.values[name] = value

    def assign(self, name, value):
        scope = self.find(name)
        (scope or self).values[name] = value


@dataclass
class Function:
    name: str
    params: list
    body: list
    closure: Scope


@dataclass(eq=False)
class Module:
    path: Path
    scope: Scope
    initial: dict

    def member(self, key):
        if key.startswith("_") or key not in self.scope.values or (
            key in self.initial and self.scope.values[key] is self.initial[key]
        ):
            raise ArtinError(f"module has no public member '{key}'")
        return self.scope.values[key]


class Returned(Exception):
    def __init__(self, value):
        self.value = value


def display(value, seen=None, nested=False):
    if value is None:
        return "null"
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, Function):
        return f"<function {value.name}>"
    if isinstance(value, Module):
        return f"<module {value.path.name}>"
    if callable(value):
        return "<builtin>"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False) if nested else value
    if isinstance(value, (list, dict)):
        seen = set() if seen is None else seen
        if id(value) in seen:
            return "<cycle>"
        seen.add(id(value))
        try:
            if isinstance(value, list):
                return "[" + ", ".join(display(v, seen, True) for v in value) + "]"
            return "{" + ", ".join(json.dumps(k, ensure_ascii=False) + ": " + display(v, seen, True)
                                    for k, v in value.items()) + "}"
        finally:
            seen.remove(id(value))
    return str(value)


def string(value):
    if not isinstance(value, str):
        raise ArtinError("expected text")
    return value


def integer(value):
    if type(value) is not int:
        raise ArtinError("expected an integer")
    return value


def collection_length(value):
    if not isinstance(value, (list, dict, str)):
        raise ArtinError("length expects text, list or dictionary")
    return len(value)


def get_index(value, key):
    if isinstance(value, dict):
        key = string(key)
        if key not in value:
            raise ArtinError(f"dictionary has no key {key!r}")
        return value[key]
    if isinstance(value, (list, str)):
        key = integer(key)
        if not -len(value) <= key < len(value):
            raise ArtinError("index out of range")
        return value[key]
    raise ArtinError("expected text, list or dictionary for indexing")


def set_index(value, key, new):
    if isinstance(value, dict):
        value[string(key)] = new
    elif isinstance(value, list):
        index = integer(key)
        if not -len(value) <= index < len(value):
            raise ArtinError("index out of range")
        value[index] = new
    else:
        raise ArtinError("only lists and dictionaries support indexed assignment")


def append_value(items, value):
    if not isinstance(items, list):
        raise ArtinError("append expects a list")
    items.append(value)
    return None


def keys(value):
    if not isinstance(value, dict):
        raise ArtinError("keys expects a dictionary")
    return list(value)


def number(value):
    if type(value) not in (int, float):
        raise ArtinError("expected a number")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ArtinError("expected true or false")
    return value


def equal(a, b, visited=None):
    if type(a) in (int, float) and type(b) in (int, float):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, (Function, Module)) or callable(a):
        return a is b
    if isinstance(a, (list, dict)):
        visited = set() if visited is None else visited
        pair = (id(a), id(b))
        if pair in visited:
            return True
        if len(a) != len(b):
            return False
        visited.add(pair)
        if isinstance(a, list):
            return all(equal(x, y, visited) for x, y in zip(a, b))
        return a.keys() == b.keys() and all(equal(a[k], b[k], visited) for k in a)
    return a == b


class Runtime:
    def __init__(self, output=print, step_limit=1_000_000, input_fn=input, source=None):
        self.output, self.remaining = output, step_limit
        self.step_limit = step_limit
        self.input_fn = input_fn
        self.modules, self.loading = {}, set()
        self.builtins = {
            "text": display, "num": lambda x: float(x) if isinstance(x, str) else number(x),
            "abs": lambda x: abs(number(x)), "sqrt": lambda x: math.sqrt(number(x)),
            "length": collection_length, "round": lambda x: round(number(x)),
            "input": lambda prompt="": self.input_fn(string(prompt)),
            "int": lambda x: int(x) if isinstance(x, str) else int(number(x)),
            "append": append_value,
            "keys": keys,
            "range": self.make_range,
            "upper": lambda x: string(x).upper(),
            "lower": lambda x: string(x).lower(),
            "trim": lambda x: string(x).strip(),
            "split": lambda x, sep: string(x).split(string(sep)),
            "join": self.join,
            "replace": lambda x, before, after: string(x).replace(string(before), string(after)),
            "read_file": lambda path: Path(string(path)).read_text(encoding="utf-8"),
            "write_file": lambda path, content: self.write_file(path, content),
        }
        self.global_scope = Scope(source=source)
        self.global_scope.values.update(self.builtins)

    @staticmethod
    def join(separator, values):
        if not isinstance(values, list):
            raise ArtinError("join expects a list")
        return string(separator).join(string(item) for item in values)

    @staticmethod
    def write_file(path, content):
        Path(string(path)).write_text(string(content), encoding="utf-8")
        return None

    def make_range(self, *values):
        if not 1 <= len(values) <= 3:
            raise ArtinError("range expects one to three integers")
        sequence = range(*(integer(v) for v in values))
        if len(sequence) > self.remaining:
            raise ArtinError("range exceeds remaining execution step limit")
        self.remaining -= len(sequence)
        return list(sequence)

    def load_module(self, file, scope):
        base = scope.source.parent if scope.source else Path.cwd()
        path = (base / file).resolve()
        if path.suffix.lower() != ".artin":
            raise ArtinError("module files must use .artin")
        if path in self.loading:
            raise ArtinError(f"circular module import: {path.name}")
        if path in self.modules:
            return self.modules[path]
        self.loading.add(path)
        try:
            local = Scope(source=path)
            local.values.update(self.builtins)
            try:
                tree = Parser(lex(path.read_text(encoding="utf-8-sig"))).block()
                self.block(tree, local)
            except (ArtinError, OSError, UnicodeError) as error:
                raise ArtinError(f"in module {path.name}: {error}") from None
            module = Module(path, local, self.builtins)
            self.modules[path] = module
            return module
        finally:
            self.loading.remove(path)

    @staticmethod
    def fail(message):
        raise ArtinError(message)

    def step(self):
        self.remaining -= 1
        if self.remaining < 0:
            raise ArtinError("execution step limit exceeded")

    def eval(self, node, scope):
        tag, line, *args = node
        try:
            self.step()
            if tag == "literal":
                return args[0]
            if tag == "name":
                return scope.get(args[0])
            if tag == "list":
                return [self.eval(item, scope) for item in args[0]]
            if tag == "dict":
                return {string(self.eval(key, scope)): self.eval(value, scope) for key, value in args[0]}
            if tag == "index":
                return get_index(self.eval(args[0], scope), self.eval(args[1], scope))
            if tag == "member":
                value = self.eval(args[0], scope)
                if isinstance(value, Module):
                    return value.member(args[1])
                raise ArtinError("member access expects a module")
            if tag == "unary":
                op, child = args
                val = self.eval(child, scope)
                if op == "not":
                    return not boolean(val)
                return -number(val) if op == "-" else number(val)
            if tag == "binary":
                op, left, right = args
                a = self.eval(left, scope)
                if op == "and":
                    return boolean(a) and boolean(self.eval(right, scope))
                if op == "or":
                    return boolean(a) or boolean(self.eval(right, scope))
                b = self.eval(right, scope)
                if op == "==":
                    return equal(a, b)
                if op == "!=":
                    return not equal(a, b)
                if op == "+" and isinstance(a, str) and isinstance(b, str):
                    return a + b
                if op == "+" and isinstance(a, list) and isinstance(b, list):
                    return a + b
                a, b = number(a), number(b)
                if op == "+": return a + b
                if op == "-": return a - b
                if op == "*": return a * b
                if op == "/": return a / b
                if op == "%": return a % b
                if op == "<": return a < b
                if op == ">": return a > b
                if op == "<=": return a <= b
                if op == ">=": return a >= b
            if tag == "call":
                callee = self.eval(args[0], scope)
                values = [self.eval(arg, scope) for arg in args[1]]
                if isinstance(callee, Function):
                    if len(values) != len(callee.params):
                        raise ArtinError(f"{callee.name} expects {len(callee.params)} arguments")
                    local = Scope(callee.closure)
                    local.values.update(zip(callee.params, values))
                    try:
                        self.block(callee.body, local)
                    except Returned as returned:
                        return returned.value
                    return None
                if callable(callee):
                    return callee(*values)
                raise ArtinError("value is not callable")
            raise ArtinError(f"unknown expression {tag}")
        except (ArtinError, ArithmeticError, ValueError, TypeError, OSError, EOFError) as error:
            if isinstance(error, ArtinError) and str(error).startswith("line "):
                raise
            raise ArtinError(f"line {line}: {error}") from None

    def block(self, statements, scope):
        for node in statements:
            tag, line, *args = node
            try:
                self.step()
                if tag == "show":
                    self.output(display(self.eval(args[0], scope)))
                elif tag == "expr":
                    self.eval(args[0], scope)
                elif tag in ("let", "assign"):
                    value = self.eval(args[1], scope)
                    (scope.declare if tag == "let" else scope.assign)(args[0], value)
                elif tag == "if":
                    cond, yes, no = args
                    self.block(yes if boolean(self.eval(cond, scope)) else no, Scope(scope))
                elif tag == "repeat":
                    count = self.eval(args[0], scope)
                    if type(count) is not int or count < 0:
                        raise ArtinError("repeat expects a non-negative integer")
                    for _ in range(count):
                        self.step()
                        self.block(args[1], Scope(scope))
                elif tag == "setindex":
                    target = self.eval(args[0], scope)
                    key = self.eval(args[1], scope)
                    set_index(target, key, self.eval(args[2], scope))
                elif tag == "import":
                    scope.declare(args[1], self.load_module(args[0], scope))
                elif tag == "for":
                    name, iterable, body = args
                    data = self.eval(iterable, scope)
                    if not isinstance(data, (str, list, dict)):
                        raise ArtinError("for expects a list, text or dictionary")
                    for item in list(data):
                        self.step()
                        local = Scope(scope)
                        local.declare(name, item)
                        self.block(body, local)
                elif tag == "while":
                    while boolean(self.eval(args[0], scope)):
                        self.step()
                        self.block(args[1], Scope(scope))
                elif tag == "fun":
                    name, params, body = args
                    scope.declare(name, Function(name, params, body, scope))
                elif tag == "return":
                    raise Returned(self.eval(args[0], scope))
            except (ArtinError, OSError, UnicodeError) as error:
                if isinstance(error, ArtinError) and str(error).startswith("line "):
                    raise
                raise ArtinError(f"line {line}: {error}") from None


def run(source, output=print, step_limit=1_000_000, input_fn=input, source_path=None):
    try:
        tree = Parser(lex(source)).block()
        runtime = Runtime(output=output, step_limit=step_limit, input_fn=input_fn,
                          source=Path(source_path).resolve() if source_path else None)
        if runtime.global_scope.source:
            runtime.loading.add(runtime.global_scope.source)
        runtime.block(tree, runtime.global_scope)
    except RecursionError:
        raise ArtinError("maximum nesting or recursion depth exceeded") from None


def shell(step_limit=1_000_000, input_fn=input, output=print, error=None):
    if error is None:
        error = lambda message: print(message, file=sys.stderr)
    runtime = Runtime(output=output, step_limit=step_limit, input_fn=input_fn)
    output(f"ARTIN {VERSION} interactive console. Type :quit to exit, :cancel to clear a block.")
    pending = []
    while True:
        try:
            line = input_fn("... " if pending else "artin> ")
        except EOFError:
            if pending:
                error("ARTIN error: incomplete block")
            return
        except KeyboardInterrupt:
            pending.clear()
            output("")
            continue
        if line.strip() == ":quit":
            return
        if line.strip() == ":cancel":
            pending.clear()
            continue
        if not pending and not line.strip():
            continue
        pending.append(line)
        try:
            tree = Parser(lex("\n".join(pending))).block()
        except IncompleteBlock:
            continue
        except (ArtinError, RecursionError) as exc:
            error(f"ARTIN error: {exc}")
            pending.clear()
            continue
        pending.clear()
        runtime.remaining = step_limit
        try:
            runtime.block(tree, runtime.global_scope)
        except (ArtinError, RecursionError) as exc:
            error(f"ARTIN error: {exc}")
        except KeyboardInterrupt:
            output("")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="artin", description="The ARTIN programming language")
    parser.add_argument("--version", action="version", version=f"ARTIN {VERSION}")
    sub = parser.add_subparsers(dest="command")
    execute = sub.add_parser("run", help="execute an ARTIN source file")
    execute.add_argument("file", type=Path)
    execute.add_argument("--max-steps", type=int, default=1_000_000)
    interactive = sub.add_parser("shell", help="start the interactive console")
    interactive.add_argument("--max-steps", type=int, default=1_000_000)
    args = parser.parse_args(argv)
    max_steps = getattr(args, "max_steps", 1_000_000)
    if max_steps <= 0:
        parser.error("--max-steps must be positive")
    try:
        if args.command in (None, "shell"):
            shell(max_steps)
        else:
            run(args.file.read_text(encoding="utf-8-sig"), step_limit=max_steps, source_path=args.file)
    except (OSError, UnicodeError, ArtinError) as error:
        prefix = f"{args.file}: " if args.command == "run" else ""
        print(f"ARTIN error: {prefix}{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""ARTIN 0.3.0 — a standalone, dependency-free tree-walking interpreter."""
import argparse
import datetime
import random
import statistics
import shutil
import tempfile
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.3.0"


class ArtinError(Exception):
    pass


class ExecutionLimitError(ArtinError):
    """Fatal execution quota failure, not catchable in ARTIN."""


class LoopBreak(Exception):
    pass


class LoopContinue(Exception):
    pass


class IncompleteBlock(ArtinError):
    pass


@dataclass
class Token:
    kind: str
    value: object
    line: int
    col: int


KEYWORDS = set("let show if else end repeat times while fun return true false null and or not for in import as elif break continue try catch raise assert".split())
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
                    if isinstance(value, float) and not math.isfinite(value):
                        raise ValueError("nonfinite numeric literal")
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
        self.tokens, self.pos, self.function_depth, self.loop_depth = tokens, 0, 0, 0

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

    def loop_body(self):
        self.loop_depth += 1
        try:
            return self.nested(("end",))
        finally:
            self.loop_depth -= 1

    def conditional(self, line):
        cond = self.expr()
        yes = self.nested(("elif", "else", "end"))
        if self.accept("elif"):
            no = [self.conditional(self.tokens[self.pos - 1].line)]
        else:
            no = self.nested(("end",)) if self.accept("else") else []
            self.expect("end")
        return ("if", line, cond, yes, no)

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
            return self.conditional(line)
        if self.accept("break"):
            if not self.loop_depth:
                raise ArtinError(f"line {line}: break outside a loop")
            return ("break", line)
        if self.accept("continue"):
            if not self.loop_depth:
                raise ArtinError(f"line {line}: continue outside a loop")
            return ("continue", line)
        if self.accept("try"):
            body = self.nested(("catch", "end"))
            self.expect("catch")
            name = self.expect("name").value
            handler = self.nested(("end",))
            self.expect("end")
            return ("try", line, body, name, handler)
        if self.accept("raise"):
            return ("raise", line, self.expr())
        if self.accept("assert"):
            cond = self.expr()
            message = self.expr() if self.accept(",") else ("literal", line, "assertion failed")
            return ("assert", line, cond, message)
        if self.accept("repeat"):
            count = self.expr()
            self.expect("times")
            body = self.loop_body()
            self.expect("end")
            return ("repeat", line, count, body)
        if self.accept("for"):
            name = self.expect("name").value
            self.expect("in")
            iterable = self.expr()
            body = self.loop_body()
            self.expect("end")
            return ("for", line, name, iterable, body)
        if self.accept("import"):
            file = self.expect("string").value
            self.expect("as")
            alias = self.expect("name").value
            return ("import", line, file, alias)
        if self.accept("while"):
            cond = self.expr()
            body = self.loop_body()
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
            previous_loop_depth, self.loop_depth = self.loop_depth, 0
            try:
                body = self.nested(("end",))
            finally:
                self.function_depth -= 1
                self.loop_depth = previous_loop_depth
            self.expect("end")
            return ("fun", line, name, params, body)
        if self.accept("return"):
            if self.function_depth == 0:
                raise ArtinError(f"line {line}: return outside a function")
            value = ("literal", line, None) if self.peek().kind == "newline" else self.expr()
            return ("return", line, value)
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


def unary(op, value):
    if op == "not":
        return not boolean(value)
    return -number(value) if op == "-" else number(value)


def binary(op, a, b):
    if op == "==":
        return equal(a, b)
    if op == "!=":
        return not equal(a, b)
    if op == "+" and (isinstance(a, str) and isinstance(b, str) or
                      isinstance(a, list) and isinstance(b, list)):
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
    raise ArtinError(f"unknown binary operator {op}")


def type_name(value):
    if value is None: return "null"
    if type(value) is bool: return "boolean"
    if type(value) is int: return "integer"
    if type(value) is float: return "decimal"
    if isinstance(value, str): return "text"
    if isinstance(value, list): return "list"
    if isinstance(value, dict): return "dictionary"
    if isinstance(value, Function) or callable(value): return "function"
    if isinstance(value, Module): return "module"
    raise ArtinError("unknown ARTIN value type")


def checked_list(value):
    if not isinstance(value, list):
        raise ArtinError("expected a list")
    return value


def numbers(value):
    return [number(v) for v in checked_list(value)]


def standard_modules():
    """A fixed, explicit collection of runtime-supported modules."""
    return {
        "math": {"pi": math.pi, "e": math.e,
                 "sqrt": lambda x: math.sqrt(number(x)),
                 "pow": lambda a, b: math.pow(number(a), number(b)),
                 "floor": lambda x: math.floor(number(x)),
                 "ceil": lambda x: math.ceil(number(x)),
                 "sin": lambda x: math.sin(number(x)),
                 "cos": lambda x: math.cos(number(x)),
                 "log": lambda x: math.log(number(x))},
        "stats": {"sum": lambda xs: sum(numbers(xs)),
                  "mean": lambda xs: statistics.mean(numbers(xs)),
                  "median": lambda xs: statistics.median(numbers(xs)),
                  "min": lambda xs: min(numbers(xs)), "max": lambda xs: max(numbers(xs))},
        "json": {"parse": lambda x: json.loads(string(x), parse_constant=reject_json_constant, parse_float=finite_float),
                 "stringify": lambda x: json.dumps(x, ensure_ascii=False, allow_nan=False)},
        "random": {"integer": lambda a, b: random.randint(integer(a), integer(b)),
                   "choice": lambda xs: random.choice(checked_list(xs)),
                   "decimal": random.random},
        "time": {"utc": lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 "unix": lambda: datetime.datetime.now(datetime.timezone.utc).timestamp()},
        "path": {"join": lambda a, b: str(Path(string(a)) / string(b)),
                 "name": lambda p: Path(string(p)).name,
                 "exists": lambda p: Path(string(p)).exists(),
                 "is_file": lambda p: Path(string(p)).is_file()},
    }


def contains(values, item):
    if isinstance(values, str):
        return string(item) in values
    if isinstance(values, dict):
        return string(item) in values
    if isinstance(values, list):
        return any(equal(v, item) for v in values)
    raise ArtinError("contains expects text, list or dictionary")


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ArtinError("nonfinite JSON number")
    return result


def reject_json_constant(value):
    raise ArtinError(f"invalid JSON number {value}")


def member(value, key):
    if isinstance(value, Module):
        return value.member(key)
    raise ArtinError("member access expects a module")


def iterable_snapshot(value):
    if not isinstance(value, (str, list, dict)):
        raise ArtinError("for expects a list, text or dictionary")
    return list(value)


def repeat_count(value):
    if type(value) is not int or value < 0:
        raise ArtinError("repeat expects a non-negative integer")
    return value


def line_error(line, error):
    if isinstance(error, ArtinError) and str(error).startswith("line "):
        return error
    cls = ExecutionLimitError if isinstance(error, ExecutionLimitError) else ArtinError
    return cls(f"line {line}: {error}")


class Runtime:
    def __init__(self, output=print, step_limit=1_000_000, input_fn=input, source=None):
        self.output, self.remaining = output, step_limit
        self.step_limit = step_limit
        self.input_fn = input_fn
        self.modules, self.loading = {}, set()
        self.standard = standard_modules()
        self.builtins = {
            "text": display, "num": lambda x: float(x) if isinstance(x, str) else number(x),
            "abs": lambda x: abs(number(x)), "sqrt": lambda x: math.sqrt(number(x)),
            "length": collection_length, "round": lambda x: round(number(x)),
            "type": type_name, "pop": lambda xs: checked_list(xs).pop(),
            "contains": lambda values, item: contains(values, item),
            "sort": lambda xs: sorted(numbers(xs)),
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
            raise ExecutionLimitError("range exceeds remaining execution step limit")
        self.remaining -= len(sequence)
        return list(sequence)

    def load_module(self, file, scope):
        if file.startswith("std:"):
            name = file[4:]
            if name not in self.standard:
                raise ArtinError(f"unknown standard module {name!r}")
            if file not in self.modules:
                local = Scope()
                local.values.update(self.standard[name])
                self.modules[file] = Module(Path(name), local, {})
            return self.modules[file]
        base = scope.source.parent if scope.source else Path.cwd()
        path = resolve_package(file[4:], base) if file.startswith("pkg:") else (base / file).resolve()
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
                cls = ExecutionLimitError if isinstance(error, ExecutionLimitError) else ArtinError
                raise cls(f"in module {path.name}: {error}") from None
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
            raise ExecutionLimitError("execution step limit exceeded")

    def invoke(self, callee, values):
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
                return member(self.eval(args[0], scope), args[1])
            if tag == "unary":
                op, child = args
                val = self.eval(child, scope)
                return unary(op, val)
            if tag == "binary":
                op, left, right = args
                a = self.eval(left, scope)
                if op == "and":
                    return boolean(a) and boolean(self.eval(right, scope))
                if op == "or":
                    return boolean(a) or boolean(self.eval(right, scope))
                b = self.eval(right, scope)
                return binary(op, a, b)
            if tag == "call":
                callee = self.eval(args[0], scope)
                values = [self.eval(arg, scope) for arg in args[1]]
                return self.invoke(callee, values)
            raise ArtinError(f"unknown expression {tag}")
        except (ArtinError, ArithmeticError, ValueError, TypeError, OSError, EOFError, IndexError) as error:
            raise line_error(line, error) from None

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
                    for _ in range(repeat_count(count)):
                        self.step()
                        try:
                            self.block(args[1], Scope(scope))
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif tag == "setindex":
                    target = self.eval(args[0], scope)
                    key = self.eval(args[1], scope)
                    set_index(target, key, self.eval(args[2], scope))
                elif tag == "import":
                    scope.declare(args[1], self.load_module(args[0], scope))
                elif tag == "for":
                    name, iterable, body = args
                    data = self.eval(iterable, scope)
                    for item in iterable_snapshot(data):
                        self.step()
                        local = Scope(scope)
                        local.declare(name, item)
                        try:
                            self.block(body, local)
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif tag == "while":
                    while boolean(self.eval(args[0], scope)):
                        self.step()
                        try:
                            self.block(args[1], Scope(scope))
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif tag == "break":
                    raise LoopBreak()
                elif tag == "continue":
                    raise LoopContinue()
                elif tag == "raise":
                    raise ArtinError(string(self.eval(args[0], scope)))
                elif tag == "assert":
                    if not boolean(self.eval(args[0], scope)):
                        raise ArtinError(string(self.eval(args[1], scope)))
                elif tag == "try":
                    body, name, handler = args
                    try:
                        self.block(body, Scope(scope))
                    except ExecutionLimitError:
                        raise
                    except ArtinError as error:
                        local = Scope(scope)
                        local.declare(name, str(error))
                        self.block(handler, local)
                elif tag == "fun":
                    name, params, body = args
                    scope.declare(name, Function(name, params, body, scope))
                elif tag == "return":
                    raise Returned(self.eval(args[0], scope))
            except (ArtinError, OSError, UnicodeError) as error:
                raise line_error(line, error) from None


class Bytecode(list):
    """A sequence of ARTIN instructions, including nested control-flow blocks."""


def compile_expression(node):
    tag, line, *args = node
    def emit(op, *values):
        return [op, line, *values]
    def expr(value):
        return compile_expression(value)
    if tag == "literal":
        return [emit("CONST", args[0])]
    if tag == "name":
        return [emit("LOAD", args[0])]
    if tag == "list":
        return [instruction for entry in args[0] for instruction in expr(entry)] + [emit("LIST", len(args[0]))]
    if tag == "dict":
        code = []
        for key, value in args[0]:
            code.extend(expr(key))
            code.append(emit("TEXT_KEY"))
            code.extend(expr(value))
        return code + [emit("DICT", len(args[0]))]
    if tag == "index":
        return expr(args[0]) + expr(args[1]) + [emit("INDEX")]
    if tag == "member":
        return expr(args[0]) + [emit("MEMBER", args[1])]
    if tag == "unary":
        return expr(args[1]) + [emit("UNARY", args[0])]
    if tag == "binary":
        op, left, right = args
        if op in ("and", "or"):
            return expr(left) + [emit("SHORT", op, expr(right))]
        return expr(left) + expr(right) + [emit("BINARY", op)]
    if tag == "call":
        return expr(args[0]) + [instruction for arg in args[1] for instruction in expr(arg)] + [emit("CALL", len(args[1]))]
    raise ArtinError(f"line {line}: cannot compile expression {tag}")


def compile_block(statements):
    code = Bytecode()
    for tag, line, *args in statements:
        def emit(op, *values):
            code.append([op, line, *values])
        def expr(value):
            code.extend(compile_expression(value))
        if tag in ("let", "assign"):
            expr(args[1])
            emit(tag.upper(), args[0])
        elif tag in ("show", "expr", "return", "raise"):
            expr(args[0])
            emit({"show":"SHOW","expr":"DROP","return":"RETURN","raise":"RAISE"}[tag])
        elif tag == "if":
            expr(args[0])
            emit("IF", compile_block(args[1]), compile_block(args[2]))
        elif tag == "repeat":
            expr(args[0])
            emit("REPEAT", compile_block(args[1]))
        elif tag == "while":
            emit("WHILE", compile_expression(args[0]), compile_block(args[1]))
        elif tag == "for":
            expr(args[1])
            emit("FOR", args[0], compile_block(args[2]))
        elif tag == "setindex":
            for value in args:
                expr(value)
            emit("SET_INDEX")
        elif tag == "import":
            emit("IMPORT", args[0], args[1])
        elif tag == "fun":
            emit("FUNCTION", args[0], args[1], compile_block(args[2]))
        elif tag in ("break", "continue"):
            emit(tag.upper())
        elif tag == "try":
            emit("TRY", compile_block(args[0]), args[1], compile_block(args[2]))
        elif tag == "assert":
            expr(args[0])
            emit("ASSERT", compile_expression(args[1]))
        else:
            raise ArtinError(f"line {line}: cannot compile statement {tag}")
    return code


class VirtualMachine(Runtime):
    """Stack VM for ARTIN's portable, versioned bytecode."""

    def __init__(self, *args, trace=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.trace = trace

    def block(self, statements, scope):
        code = statements if isinstance(statements, Bytecode) else compile_block(statements)
        self.execute(code, scope)

    def execute(self, code, scope, expression=False):
        stack = []
        def take(count):
            if type(count) is not int or count < 0 or count > len(stack):
                raise ArtinError("invalid bytecode stack count")
            if not count:
                return []
            values = stack[-count:]
            del stack[-count:]
            return values
        for instruction in code:
            op, line, *args = instruction
            try:
                self.step()
                if self.trace is not None:
                    self.trace(f"{scope.source or '<shell>'}:{line} {op} stack={len(stack)}")
                if op == "CONST":
                    stack.append(args[0])
                elif op == "LOAD":
                    stack.append(scope.get(args[0]))
                elif op == "LIST":
                    stack.append(take(args[0]))
                elif op == "TEXT_KEY":
                    stack.append(string(stack.pop()))
                elif op == "DICT":
                    vals = take(args[0] * 2)
                    stack.append(dict(zip(vals[::2], vals[1::2])))
                elif op == "INDEX":
                    value, key = take(2)
                    stack.append(get_index(value, key))
                elif op == "MEMBER":
                    stack.append(member(stack.pop(), args[0]))
                elif op == "UNARY":
                    stack.append(unary(args[0], stack.pop()))
                elif op == "BINARY":
                    a, b = take(2)
                    stack.append(binary(args[0], a, b))
                elif op == "SHORT":
                    a = boolean(stack.pop())
                    if args[0] == "and":
                        stack.append(a and boolean(self.execute(args[1], scope, True)))
                    else:
                        stack.append(a or boolean(self.execute(args[1], scope, True)))
                elif op == "CALL":
                    values = take(args[0])
                    stack.append(self.invoke(stack.pop(), values))
                elif op == "SHOW":
                    self.output(display(stack.pop()))
                elif op == "DROP":
                    stack.pop()
                elif op in ("LET", "ASSIGN"):
                    (scope.declare if op == "LET" else scope.assign)(args[0], stack.pop())
                elif op == "SET_INDEX":
                    target, key, value = take(3)
                    set_index(target, key, value)
                elif op == "IF":
                    self.execute(args[0] if boolean(stack.pop()) else args[1], Scope(scope))
                elif op == "REPEAT":
                    for _ in range(repeat_count(stack.pop())):
                        self.step()
                        try:
                            self.execute(args[0], Scope(scope))
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif op == "FOR":
                    for item in iterable_snapshot(stack.pop()):
                        self.step()
                        local = Scope(scope)
                        local.declare(args[0], item)
                        try:
                            self.execute(args[1], local)
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif op == "WHILE":
                    while boolean(self.execute(args[0], scope, True)):
                        self.step()
                        try:
                            self.execute(args[1], Scope(scope))
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif op == "FUNCTION":
                    name, params, body = args
                    scope.declare(name, Function(name, params, Bytecode(body), scope))
                elif op == "IMPORT":
                    scope.declare(args[1], self.load_module(args[0], scope))
                elif op == "RETURN":
                    raise Returned(stack.pop())
                elif op == "BREAK":
                    raise LoopBreak()
                elif op == "CONTINUE":
                    raise LoopContinue()
                elif op == "RAISE":
                    raise ArtinError(string(stack.pop()))
                elif op == "ASSERT":
                    if not boolean(stack.pop()):
                        raise ArtinError(string(self.execute(args[0], scope, True)))
                elif op == "TRY":
                    try:
                        self.execute(args[0], Scope(scope))
                    except ExecutionLimitError:
                        raise
                    except ArtinError as error:
                        local = Scope(scope)
                        local.declare(args[1], str(error))
                        self.execute(args[2], local)
                else:
                    raise ArtinError(f"unknown bytecode instruction {op}")
            except (ArtinError, ArithmeticError, ValueError, TypeError, OSError, EOFError, IndexError) as error:
                raise line_error(line, error) from None
        if expression:
            if len(stack) != 1:
                raise ArtinError("invalid expression bytecode stack")
            return stack.pop()
        if stack:
            raise ArtinError("invalid statement bytecode stack")


# Portable bytecode is JSON data. Validate its instruction schema before execution.
BYTECODE_VERSION = 1
BYTECODE_SCHEMA = {
    "CONST":("scalar",),"LOAD":("name",),"LIST":("count",),"TEXT_KEY":(),
    "DICT":("count",),"INDEX":(),"MEMBER":("name",),"UNARY":("unary",),
    "BINARY":("binary",),"SHORT":("logical","expression"),"CALL":("count",),
    "SHOW":(),"DROP":(),"LET":("name",),"ASSIGN":("name",),"SET_INDEX":(),
    "IF":("block","block"),"REPEAT":("loop",),"FOR":("name","loop"),
    "WHILE":("expression","loop"),"FUNCTION":("name","params","function"),
    "IMPORT":("text","name"),"RETURN":(),"BREAK":(),"CONTINUE":(),
    "RAISE":(),"ASSERT":("expression",),"TRY":("block","name","block")
}
EXPRESSION_OPS = {"CONST","LOAD","LIST","TEXT_KEY","DICT","INDEX","MEMBER","UNARY","BINARY","SHORT","CALL"}


def validate_bytecode(code, expression=False, loops=0, function=False, depth=0):
    if depth > 150 or not isinstance(code, list):
        raise ArtinError("invalid bytecode block")
    height = 0
    for instruction in code:
        if not isinstance(instruction, list) or len(instruction) < 2:
            raise ArtinError("invalid bytecode instruction")
        op, line, *args = instruction
        if not isinstance(op, str) or op not in BYTECODE_SCHEMA or type(line) is not int or line < 1:
            raise ArtinError("invalid bytecode opcode or line")
        if expression and op not in EXPRESSION_OPS:
            raise ArtinError("statement in expression bytecode")
        if op in ("BREAK","CONTINUE") and not loops:
            raise ArtinError("loop control outside a bytecode loop")
        if op == "RETURN" and not function:
            raise ArtinError("return outside a bytecode function")
        schema = BYTECODE_SCHEMA[op]
        if len(args) != len(schema):
            raise ArtinError(f"invalid bytecode arguments for {op}")
        for value, kind in zip(args, schema):
            if kind in ("block","expression","loop","function"):
                validate_bytecode(value, kind=="expression",
                                  0 if kind=="function" else loops + (kind=="loop"),
                                  function or kind=="function", depth+1)
            elif kind == "scalar":
                if (value is not None and type(value) not in (bool,int,float,str)) or (type(value) is float and not math.isfinite(value)):
                    raise ArtinError("invalid bytecode constant")
            elif kind == "name":
                if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*",value) or value in KEYWORDS:
                    raise ArtinError("invalid bytecode name")
            elif kind == "text":
                if not isinstance(value,str): raise ArtinError("invalid bytecode text")
            elif kind == "count":
                if type(value) is not int or value < 0: raise ArtinError("invalid bytecode count")
            elif kind == "params":
                if not isinstance(value,list) or any(not isinstance(v,str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*",v) or v in KEYWORDS for v in value) or len(set(value))!=len(value):
                    raise ArtinError("invalid bytecode parameters")
            elif kind == "unary" and value not in ("not","-","+"):
                raise ArtinError("invalid bytecode unary operator")
            elif kind == "binary" and value not in ("+","-","*","/","%","<",">","<=",">=","==","!="):
                raise ArtinError("invalid bytecode binary operator")
            elif kind == "logical" and value not in ("and","or"):
                raise ArtinError("invalid bytecode logical operator")
        if op in ("CONST","LOAD"):
            consumed, produced = 0, 1
        elif op in ("LIST","DICT","CALL"):
            consumed = args[0] * 2 if op=="DICT" else args[0] + (op=="CALL")
            produced = 1
        elif op in ("INDEX","BINARY"):
            consumed, produced = 2, 1
        elif op in ("TEXT_KEY","MEMBER","UNARY","SHORT"):
            consumed, produced = 1, 1
        elif op in ("SHOW","DROP","LET","ASSIGN","IF","FOR","REPEAT","RETURN","RAISE","ASSERT"):
            consumed, produced = 1, 0
        elif op == "SET_INDEX":
            consumed, produced = 3, 0
        else:
            consumed, produced = 0, 0
        if height < consumed:
            raise ArtinError("bytecode stack underflow")
        height += produced-consumed
    if height != (1 if expression else 0):
        raise ArtinError("invalid bytecode stack balance")


def compile_source(source):
    try:
        code = compile_block(Parser(lex(source)).block())
        validate_bytecode(code)
        return code
    except RecursionError:
        raise ArtinError("maximum compilation depth exceeded") from None


def bytecode_document(code):
    return {"format":"ARTIN bytecode","version":BYTECODE_VERSION,"instructions":code}


def load_bytecode(source):
    try:
        document = json.loads(source, parse_constant=reject_json_constant, parse_float=finite_float)
        if (not isinstance(document,dict) or document.get("format")!="ARTIN bytecode"
            or type(document.get("version")) is not int or document["version"]!=BYTECODE_VERSION):
            raise ArtinError("unsupported ARTIN bytecode format or version")
        code = document.get("instructions")
        validate_bytecode(code)
        return Bytecode(code)
    except (ValueError, RecursionError) as error:
        raise ArtinError(f"invalid bytecode: {error}") from None


def run_bytecode(code, output=print, step_limit=1_000_000, input_fn=input, source_path=None, trace=None):
    try:
        validate_bytecode(code)
        runtime = VirtualMachine(output=output, step_limit=step_limit, input_fn=input_fn,
                                 source=Path(source_path).resolve() if source_path else None, trace=trace)
        if runtime.global_scope.source:
            runtime.loading.add(runtime.global_scope.source)
        runtime.block(Bytecode(code), runtime.global_scope)
    except RecursionError:
        raise ArtinError("maximum nesting or recursion depth exceeded") from None


def run(source, output=print, step_limit=1_000_000, input_fn=input, source_path=None, engine="tree", trace=None):
    if engine == "vm":
        return run_bytecode(compile_source(source), output, step_limit, input_fn, source_path, trace)
    if engine != "tree":
        raise ArtinError("unknown execution engine")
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


PACKAGE_MANIFEST = "artin.json"
PACKAGE_DIRECTORY = "artin_packages"


def package_name(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}",value):
        raise ArtinError("package names must contain lowercase letters, digits, hyphens or underscores and start with a letter")
    return value


def read_manifest(directory):
    manifest_path = directory / PACKAGE_MANIFEST
    if manifest_path.is_symlink():
        raise ArtinError("package manifest cannot be a symbolic link")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError,ValueError) as error:
        raise ArtinError(f"cannot read package manifest: {error}") from None
    if not isinstance(manifest,dict):
        raise ArtinError("package manifest must be a JSON object")
    name = package_name(manifest.get("name"))
    version = manifest.get("version")
    if not isinstance(version,str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version):
        raise ArtinError("package version must have the form major.minor.patch")
    entry = manifest.get("entry")
    if not isinstance(entry,str) or not entry or Path(entry).is_absolute() or Path(entry).drive:
        raise ArtinError("package entry must be a relative .artin path")
    relative = Path(entry)
    if ".." in relative.parts or relative.suffix.lower() != ".artin":
        raise ArtinError("package entry must remain inside the package and use .artin")
    path = directory
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ArtinError("package entry cannot include symbolic links")
    if not path.is_file() or not path.resolve().is_relative_to(directory.resolve()):
        raise ArtinError("package entry does not exist inside its package")
    return {"name":name,"version":version,"entry":entry}


def find_project(base):
    base = base.resolve()
    for candidate in (base,*base.parents):
        if (candidate/PACKAGE_MANIFEST).is_file() and not candidate.parent.name == PACKAGE_DIRECTORY:
            return candidate
    raise ArtinError("no ARTIN project found; run artin init to create one")


def init_project(directory, name=None):
    root = directory.resolve()
    name = package_name(name or root.name.lower().replace(" ","-"))
    manifest = root/PACKAGE_MANIFEST
    main = root/"main.artin"
    if manifest.exists() or manifest.is_symlink() or main.exists() or main.is_symlink():
        raise ArtinError("project files already exist; init does not overwrite them")
    root.mkdir(parents=True,exist_ok=True)
    with manifest.open("x",encoding="utf-8") as target:
        json.dump({"name":name,"version":"0.1.0","entry":"main.artin"},target,indent=2)
        target.write("\n")
    try:
        with main.open("x",encoding="utf-8") as target:
            target.write('show "Hello, ARTIN!"\n')
    except OSError:
        manifest.unlink()
        raise
    return root


def install_package(root, source):
    root,source = root.resolve(),source.resolve()
    manifest = read_manifest(source)
    packages = root/PACKAGE_DIRECTORY
    if packages.is_symlink():
        raise ArtinError("package directory cannot be a symbolic link")
    target = packages/manifest["name"]
    if target.exists() or target.is_symlink():
        raise ArtinError(f"package {manifest['name']} is already installed")
    if source == root or packages.is_relative_to(source):
        raise ArtinError("package source cannot contain the destination project package directory")
    packages.mkdir(exist_ok=True)
    # Stage the copy, then move it only after its manifest and entry validate.
    with tempfile.TemporaryDirectory(prefix=".artin-install-",dir=packages) as temporary:
        stage = Path(temporary)/"package"
        stage.mkdir()
        for file in source.rglob("*"):
            relative = file.relative_to(source)
            if any(part.startswith(".") or part==PACKAGE_DIRECTORY for part in relative.parts):
                continue
            if file.is_symlink():
                raise ArtinError("package sources cannot contain symbolic links")
            if file.is_file() and file.suffix.lower()==".artin":
                destination = stage/relative
                destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(file,destination)
        (stage/PACKAGE_MANIFEST).write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        read_manifest(stage)
        if target.exists() or target.is_symlink():
            raise ArtinError("package destination already exists")
        stage.rename(target)
    return manifest


def list_packages(root):
    packages=root/PACKAGE_DIRECTORY
    if not packages.exists():
        return []
    if packages.is_symlink() or not packages.is_dir():
        raise ArtinError("invalid project package directory")
    results=[]
    for entry in sorted(packages.iterdir()):
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise ArtinError("package directory cannot contain symbolic links")
        if entry.is_dir() and (entry/PACKAGE_MANIFEST).is_file():
            results.append(read_manifest(entry))
    return results


def resolve_package(name, base):
    name=package_name(name)
    root=find_project(base)
    packages=root/PACKAGE_DIRECTORY
    directory=packages/name
    if packages.is_symlink() or directory.is_symlink():
        raise ArtinError("package directory cannot contain symbolic links")
    if not directory.is_dir():
        raise ArtinError(f"package {name!r} is not installed")
    manifest=read_manifest(directory)
    if manifest["name"]!=name:
        raise ArtinError("installed package name does not match its directory")
    return (directory/manifest["entry"]).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="artin", description="The ARTIN programming language")
    parser.add_argument("--version", action="version", version=f"ARTIN {VERSION}")
    sub = parser.add_subparsers(dest="command")
    execute = sub.add_parser("run", help="execute an ARTIN source file")
    execute.add_argument("file", type=Path)
    execute.add_argument("--max-steps", type=int, default=1_000_000)
    execute.add_argument("--engine", choices=["tree", "vm"], default="vm")
    execute.add_argument("--trace", action="store_true", help="write bytecode instruction trace to stderr")
    compile_cmd = sub.add_parser("compile", help="compile source into portable ARTIN bytecode")
    compile_cmd.add_argument("file", type=Path)
    compile_cmd.add_argument("-o", "--output", type=Path, help="output .artc file")
    check = sub.add_parser("check", help="check source syntax and compilation")
    check.add_argument("file", type=Path)
    bytecode_cmd = sub.add_parser("exec", help="execute compiled ARTIN bytecode")
    bytecode_cmd.add_argument("file", type=Path)
    bytecode_cmd.add_argument("--max-steps", type=int, default=1_000_000)
    bytecode_cmd.add_argument("--trace", action="store_true")
    projects = sub.add_parser("init", help="create an ARTIN project or package")
    projects.add_argument("directory", type=Path, nargs="?", default=Path.cwd())
    projects.add_argument("--name", help="project name (defaults to folder name)")
    packages = sub.add_parser("pkg", help="manage project-local ARTIN source packages")
    pkg_sub = packages.add_subparsers(dest="pkg_action", required=True)
    add = pkg_sub.add_parser("add", help="install a package from a local directory")
    add.add_argument("directory", type=Path)
    pkg_sub.add_parser("list", help="list project-local packages")
    interactive = sub.add_parser("shell", help="start the interactive console")
    interactive.add_argument("--max-steps", type=int, default=1_000_000)
    args = parser.parse_args(argv)
    max_steps = getattr(args, "max_steps", 1_000_000)
    if max_steps <= 0:
        parser.error("--max-steps must be positive")
    try:
        trace = (lambda message: print(message, file=sys.stderr)) if getattr(args,"trace",False) else None
        if args.command == "init":
            created = init_project(args.directory, args.name)
            print(f"Created project {created}")
        elif args.command == "pkg":
            root = find_project(Path.cwd())
            if args.pkg_action == "add":
                manifest = install_package(root, args.directory)
                print(f"Installed {manifest['name']} {manifest['version']}")
            else:
                for manifest in list_packages(root):
                    print(f"{manifest['name']} {manifest['version']}")
        elif args.command in (None, "shell"):
            shell(max_steps)
        elif args.command == "compile":
            output = args.output or args.file.with_suffix(".artc")
            if output.resolve() == args.file.resolve():
                raise ArtinError("bytecode output cannot overwrite source")
            code = compile_source(args.file.read_text(encoding="utf-8-sig"))
            output.write_text(json.dumps(bytecode_document(code), ensure_ascii=False, allow_nan=False), encoding="utf-8")
            print(f"Compiled {output}")
        elif args.command == "check":
            compile_source(args.file.read_text(encoding="utf-8-sig"))
            print(f"OK: {args.file}")
        elif args.command == "exec":
            code = load_bytecode(args.file.read_text(encoding="utf-8-sig"))
            run_bytecode(code, step_limit=max_steps, source_path=args.file, trace=trace)
        else:
            if trace and args.engine != "vm":
                raise ArtinError("instruction tracing requires the VM engine")
            run(args.file.read_text(encoding="utf-8-sig"), step_limit=max_steps, source_path=args.file, engine=args.engine, trace=trace)
    except (OSError, UnicodeError, ArtinError, ValueError) as error:
        prefix = f"{args.file}: " if hasattr(args, "file") else ""
        print(f"ARTIN error: {prefix}{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())

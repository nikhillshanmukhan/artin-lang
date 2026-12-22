"""ARTIN 1.0.0 — a dependency-free interpreter, bytecode compiler and virtual machine."""
import argparse
import gc
import hashlib
from artin_install import install_release
from artin_lsp import serve as lsp_serve
import os
from concurrent.futures import ThreadPoolExecutor
from artin_native import build_native
from artin_debugger import Debugger, DebugQuit
import random
import statistics
import shutil
import tempfile
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from artin_stdlib import extended_modules

VERSION = "1.1.0"
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_BYTECODE_BYTES = 32 * 1024 * 1024
MAX_TOKENS = 250_000
MAX_INSTRUCTIONS = 250_000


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


KEYWORDS = set("let show if else end repeat times while fun return true false null and or not for in import as elif break continue try catch raise assert class extends const".split())
PATTERN = re.compile(
    r'(?P<comment>\#[^\n]*)|(?P<space>[ \t\r]+)|(?P<newline>\n)|'
    r'(?P<number>[0-9]+(?:\.[0-9]+)?)|(?P<string>"(?:[^"\\\n]|\\.)*")|'
    r'(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<op>==|!=|<=|>=|[+\-*/%<>=(),\[\]{}:.])'
)


def read_program(path, limit=MAX_SOURCE_BYTES):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit+1)
    if len(raw)>limit:
        raise ArtinError(f"program exceeds {limit} byte input limit")
    return raw.decode("utf-8-sig")


def lex(source):
    if not isinstance(source,str) or len(source)>MAX_SOURCE_BYTES:
        raise ArtinError("source exceeds input limit or is not text")
    tokens, pos, line, col = [], 0, 1, 1
    delimiters = []
    pairs = {")":"(", "]":"[", "}":"{"}
    while pos < len(source):
        match = PATTERN.match(source, pos)
        if not match:
            raise ArtinError(f"line {line}, column {col}: unexpected character {source[pos]!r}")
        kind, raw = match.lastgroup, match.group()
        if kind == "newline":
            if not delimiters:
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
            if kind in ("(", "[", "{"):
                delimiters.append(kind)
            elif kind in pairs:
                if not delimiters or delimiters[-1]!=pairs[kind]:
                    raise ArtinError(f"line {line}, column {col}: unmatched delimiter {kind}")
                delimiters.pop()
            tokens.append(Token(kind, value, line, col))
            if len(tokens)>MAX_TOKENS:
                raise ArtinError("source token limit exceeded")
        if len(tokens)>MAX_TOKENS:
            raise ArtinError("source token limit exceeded")
        pos += len(raw)
        col += len(raw)
    if delimiters:
        raise IncompleteBlock(f"line {line}: unclosed delimiter {delimiters[-1]}")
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

    def annotation(self):
        if not self.accept(":"):
            return None
        token = self.peek()
        if token.kind not in ("name", "null", "class"):
            raise ArtinError(f"line {token.line}, column {token.col}: expected type name")
        self.pos += 1
        return token.value

    def declaration(self, line, constant=False):
        name = self.expect("name").value
        annotation = self.annotation()
        self.expect("=")
        return ("declare", line, name, annotation, constant, self.expr())

    def function(self, line, method=False):
        name = self.expect("name").value
        self.expect("(")
        params, types = [], []
        if self.peek().kind != ")":
            while True:
                param = self.expect("name").value
                if method and param in ("self", "super"):
                    raise ArtinError(f"line {line}: method parameter cannot be {param}")
                params.append(param)
                types.append(self.annotation())
                if not self.accept(","):
                    break
        if len(params) != len(set(params)):
            raise ArtinError(f"line {line}: duplicate function parameter")
        self.expect(")")
        result_type = self.annotation()
        self.function_depth += 1
        previous_loop_depth, self.loop_depth = self.loop_depth, 0
        try:
            body = self.nested(("end",))
        finally:
            self.function_depth -= 1
            self.loop_depth = previous_loop_depth
        self.expect("end")
        return ("fun", line, name, params, types, result_type, body)

    def class_definition(self, line):
        name = self.expect("name").value
        base = self.expr() if self.accept("extends") else ("literal", line, None)
        self.expect("newline")
        fields, methods = [], []
        while True:
            while self.accept("newline"):
                pass
            if self.accept("end"):
                break
            token = self.peek()
            if token.kind == "eof":
                raise IncompleteBlock(f"line {token.line}: expected end, found eof")
            if self.accept("let"):
                fields.append(self.declaration(token.line)[2:])
            elif self.accept("const"):
                fields.append(self.declaration(token.line, True)[2:])
            elif self.accept("fun"):
                methods.append(self.function(token.line, True)[2:])
            else:
                raise ArtinError(f"line {token.line}: class body expects let, const or fun")
            self.expect("newline")
        return ("class", line, name, base, fields, methods)

    def statement(self):
        t = self.peek()
        line = t.line
        if self.accept("let"):
            return self.declaration(line)
        if self.accept("const"):
            return self.declaration(line, True)
        if self.accept("class"):
            return self.class_definition(line)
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
            return self.function(line)
        if self.accept("return"):
            if self.function_depth == 0:
                raise ArtinError(f"line {line}: return outside a function")
            value = ("literal", line, None) if self.peek().kind == "newline" else self.expr()
            return ("return", line, value)
        if t.kind == "name" and self.tokens[self.pos + 1].kind == "=":
            self.pos += 2
            return ("assign", line, t.value, self.expr())
        value = self.expr()
        if value[0] in ("index", "member") and self.accept("="):
            return ("setindex" if value[0] == "index" else "setmember",
                    line, value[2], value[3], self.expr())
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
    # Most loop scopes have no typed or constant bindings. Allocate metadata only on demand.
    __slots__ = ("parent", "values", "types", "constants", "access_class", "source", "__weakref__")

    def __init__(self, parent=None, source=None):
        self.parent, self.values = parent, {}
        self.types, self.constants = None, None
        self.access_class = parent.access_class if parent else None
        self.source = source if source is not None else (parent.source if parent else None)

    def find(self, name):
        scope = self
        while scope is not None:
            if name in scope.values:
                return scope
            scope = scope.parent
        return None

    def get(self, name):
        scope = self.find(name)
        if scope is None:
            raise ArtinError(f"undefined name '{name}'")
        return scope.values[name]

    def declare(self, name, value, annotation=None, constant=False):
        if name in self.values:
            raise ArtinError(f"'{name}' is already declared in this scope")
        constraint = resolve_type(annotation, self)
        require_type(constraint, value, name)
        self.values[name] = value
        if constraint is not None:
            if self.types is None:
                self.types = {}
            self.types[name] = constraint
        if constant:
            if self.constants is None:
                self.constants = set()
            self.constants.add(name)

    def assign(self, name, value):
        scope = self.find(name)
        if scope is None:
            self.values[name] = value
            return
        if scope.constants is not None and name in scope.constants:
            raise ArtinError(f"cannot assign to constant '{name}'")
        if scope.types is not None:
            require_type(scope.types.get(name), value, name)
        scope.values[name] = value


@dataclass(eq=False)
class Function:
    name: str
    params: list
    body: list
    closure: Scope
    param_types: list = field(default_factory=list)
    return_type: str | None = None
    owner: object = None

    def signature(self):
        return tuple(t if t not in (None, "any") else None
                     for t in (self.param_types or [None] * len(self.params)))


@dataclass(eq=False)
class Overloads:
    name: str
    functions: list


@dataclass(eq=False)
class ArtinClass:
    name: str
    base: object
    closure: Scope
    fields: list = field(default_factory=list)
    methods: dict = field(default_factory=dict)

    def ancestry(self):
        current = self
        while current is not None:
            yield current
            current = current.base

    def candidates(self, name):
        functions, seen = [], set()
        for cls in self.ancestry():
            for fn in cls.methods.get(name, []):
                signature = fn.signature()
                if signature not in seen:
                    seen.add(signature)
                    functions.append(fn)
        return functions


@dataclass(eq=False)
class ArtinObject:
    cls: ArtinClass
    fields: dict = field(default_factory=dict)
    owners: dict = field(default_factory=dict)
    types: dict = field(default_factory=dict)
    constants: set = field(default_factory=set)


@dataclass(eq=False)
class BoundMethod:
    receiver: ArtinObject
    overloads: Overloads


@dataclass(eq=False)
class Super:
    receiver: ArtinObject
    base: ArtinClass | None


BUILTIN_TYPES = {"any", "null", "boolean", "integer", "decimal", "number", "text",
                 "list", "dictionary", "function", "module", "class", "object"}


def resolve_type(annotation, scope):
    if annotation is None or annotation == "any":
        return None
    if annotation in BUILTIN_TYPES:
        return annotation
    try:
        target = scope.get(annotation)
    except ArtinError:
        raise ArtinError(f"unknown type '{annotation}'") from None
    if not isinstance(target, ArtinClass):
        raise ArtinError(f"unknown type '{annotation}'")
    return target


def match_type(constraint, value):
    """Return specificity rank, or None when a value fails a type."""
    if constraint is None:
        return 0
    if isinstance(constraint, ArtinClass):
        if isinstance(value, ArtinObject):
            for distance, ancestor in enumerate(value.cls.ancestry()):
                if ancestor is constraint:
                    return max(3, 1000 - distance)
        return None
    if constraint == "number":
        return 1 if type(value) in (int, float) else None
    if constraint == "object":
        return 1 if isinstance(value, ArtinObject) else None
    if isinstance(value, ArtinObject):
        return None
    return 2 if type_name(value) == constraint else None


def require_type(constraint, value, name):
    if match_type(constraint, value) is None:
        expected = constraint.name if isinstance(constraint, ArtinClass) else constraint
        raise ArtinError(f"'{name}' expects {expected}, got {type_name(value)}")


def define_function(scope, fn):
    name = fn.name
    if name not in scope.values:
        scope.declare(name, fn)
        return
    previous = scope.values[name]
    if (scope.constants is not None and name in scope.constants) or not isinstance(previous, (Function, Overloads)):
        raise ArtinError(f"'{name}' is already declared in this scope")
    candidates = [previous] if isinstance(previous, Function) else previous.functions
    if any(old.signature() == fn.signature() for old in candidates):
        raise ArtinError(f"duplicate overload for '{name}'")
    scope.values[name] = Overloads(name, candidates + [fn])


def select_function(candidates, values, name):
    # The common non-overloaded call does not need ranking lists or dominance checks.
    if len(candidates) == 1:
        fn = candidates[0]
        if len(fn.params) != len(values):
            raise ArtinError(f"{name} expects {len(fn.params)} arguments")
        constraints = [resolve_type(t, fn.closure) for t in fn.signature()]
        if any(match_type(t, v) is None for t, v in zip(constraints, values)):
            raise ArtinError(f"no matching overload for '{name}' with supplied argument types")
        return fn, constraints
    arity = [fn for fn in candidates if len(fn.params) == len(values)]
    if not arity:
        expected = ", ".join(str(n) for n in sorted({len(fn.params) for fn in candidates}))
        raise ArtinError(f"{name} expects {expected} arguments")
    matches = []
    for fn in arity:
        constraints = [resolve_type(t, fn.closure) for t in fn.signature()]
        ranks = [match_type(t, v) for t, v in zip(constraints, values)]
        if all(rank is not None for rank in ranks):
            matches.append((ranks, fn, constraints))
    if not matches:
        raise ArtinError(f"no matching overload for '{name}' with supplied argument types")
    # A candidate must be no less specific in every parameter than its competitors.
    best = [candidate for candidate in matches if not any(
        other is not candidate and
        all(b >= a for a, b in zip(candidate[0], other[0])) and
        any(b > a for a, b in zip(candidate[0], other[0]))
        for other in matches)]
    if len(best) != 1:
        raise ArtinError(f"ambiguous overload for '{name}'")
    return best[0][1], best[0][2]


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
    if isinstance(value, (Function, Overloads)):
        return f"<function {value.name}>"
    if isinstance(value, BoundMethod):
        return f"<method {value.overloads.name}>"
    if isinstance(value, ArtinClass):
        return f"<class {value.name}>"
    if isinstance(value, ArtinObject):
        return f"<{value.cls.name} object>"
    if isinstance(value, Super):
        return "<super>"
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
    if isinstance(a, (Function, Module, Overloads, BoundMethod, ArtinClass, ArtinObject, Super)) or callable(a):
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
    if isinstance(value, (Function, Overloads, BoundMethod)) or callable(value): return "function"
    if isinstance(value, Module): return "module"
    if isinstance(value, ArtinClass): return "class"
    if isinstance(value, ArtinObject): return value.cls.name
    if isinstance(value, Super): return "super"
    raise ArtinError("unknown ARTIN value type")


def checked_list(value):
    if not isinstance(value, list):
        raise ArtinError("expected a list")
    return value


def numbers(value):
    return [number(v) for v in checked_list(value)]


def standard_modules():
    """A fixed, explicit collection of runtime-supported modules."""
    modules = {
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
        "random": {"integer": lambda a, b: random.randint(integer(a), integer(b)),
                   "choice": lambda xs: random.choice(checked_list(xs)),
                   "decimal": random.random},
        "path": {"join": lambda a, b: str(Path(string(a)) / string(b)),
                 "name": lambda p: Path(string(p)).name,
                 "exists": lambda p: Path(string(p)).exists(),
                 "is_file": lambda p: Path(string(p)).is_file()},
    }
    for name, exports in extended_modules().items():
        modules.setdefault(name, {}).update(exports)
    return modules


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


def member(value, key, scope):
    if isinstance(value, Module):
        return value.member(key)
    base = value.base if isinstance(value, Super) else None
    instance = value.receiver if isinstance(value, Super) else value
    if not isinstance(instance, ArtinObject):
        raise ArtinError("member access expects a module or object")
    if key in instance.fields and not isinstance(value, Super):
        if key.startswith("_") and instance.owners[key] is not scope.access_class:
            raise ArtinError(f"private member '{key}' is not accessible")
        return instance.fields[key]
    cls = base if isinstance(value, Super) else instance.cls
    if cls is None:
        raise ArtinError("class has no base class")
    if key.startswith("_"):
        owner = scope.access_class
        candidates = owner.methods.get(key, []) if owner and owner in cls.ancestry() else []
        if not candidates:
            raise ArtinError(f"private member '{key}' is not accessible")
    else:
        candidates = cls.candidates(key)
    if not candidates:
        raise ArtinError(f"object has no member '{key}'")
    return BoundMethod(instance, Overloads(key, candidates))


def set_member(value, key, new, scope):
    if not isinstance(value, ArtinObject):
        raise ArtinError("member assignment expects an object")
    if key in value.fields:
        if key.startswith("_") and value.owners[key] is not scope.access_class:
            raise ArtinError(f"private member '{key}' is not accessible")
        if key in value.constants:
            raise ArtinError(f"cannot assign to constant field '{key}'")
        require_type(value.types.get(key), new, key)
    else:
        if not scope.access_class or scope.access_class not in value.cls.ancestry():
            raise ArtinError(f"cannot create field '{key}' outside a method")
        if value.cls.candidates(key):
            raise ArtinError(f"field '{key}' conflicts with a method")
        value.owners[key] = scope.access_class
    value.fields[key] = new


def is_instance(value, cls):
    if not isinstance(cls, ArtinClass):
        raise ArtinError("is_instance expects a class")
    return isinstance(value, ArtinObject) and cls in value.cls.ancestry()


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
    def __init__(self, output=print, step_limit=1_000_000, input_fn=input, source=None, allow_parallel=True):
        if type(step_limit) is not int or step_limit<=0:
            raise ArtinError("execution step limit must be a positive integer")
        self.output, self.remaining = output, step_limit
        self.step_limit = step_limit
        self.input_fn = input_fn
        self.modules, self.loading = {}, set()
        self.standard = standard_modules()
        self.allow_parallel = allow_parallel
        self.debugger = None
        self.standard["task"] = {"parallel": self.parallel}
        self.standard["runtime"] = {"stats": self.runtime_stats, "collect": gc.collect}
        self.builtins = {
            "text": display, "num": lambda x: float(x) if isinstance(x, str) else number(x),
            "abs": lambda x: abs(number(x)), "sqrt": lambda x: math.sqrt(number(x)),
            "length": collection_length, "round": lambda x: round(number(x)),
            "type": type_name, "is_instance": is_instance, "pop": lambda xs: checked_list(xs).pop(),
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

    def runtime_stats(self):
        return {"steps_used": self.step_limit - self.remaining,
                "steps_remaining": self.remaining,
                "gc_counts": list(gc.get_count())}

    def parallel(self, sources, workers=4, steps=10000):
        if not self.allow_parallel:
            raise ArtinError("nested parallel tasks are disabled")
        if not isinstance(sources, list) or len(sources) > 32 or any(
                type(source) is not str or len(source) > 65536 for source in sources):
            raise ArtinError("parallel expects up to 32 source strings of at most 65536 characters")
        if type(workers) is not int or not 1 <= workers <= 8:
            raise ArtinError("workers must be an integer from 1 to 8")
        if type(steps) is not int or not 1 <= steps <= 1000000:
            raise ArtinError("task steps must be an integer from 1 to 1000000")
        budget = len(sources) * steps
        if budget > self.remaining:
            raise ExecutionLimitError("parallel tasks exceed remaining execution step limit")
        self.remaining -= budget
        def task(source):
            output = []
            size = 0
            def capture(message):
                nonlocal size
                size += len(message)
                if size > 65536 or len(output) >= 4096:
                    raise ExecutionLimitError("task output limit exceeded")
                output.append(message)
            def no_input(prompt):
                raise ArtinError("interactive input is disabled in parallel tasks")
            try:
                worker = VirtualMachine(output=capture, input_fn=no_input, step_limit=steps,
                                        source=self.global_scope.source, allow_parallel=False)
                if worker.global_scope.source:
                    worker.loading.add(worker.global_scope.source)
                worker.block(compile_source(source), worker.global_scope)
                return {"ok": True, "output": output, "error": None}
            except (ArtinError, RecursionError, ValueError, OSError) as error:
                return {"ok": False, "output": output, "error": str(error)}
        if not sources:
            return []
        with ThreadPoolExecutor(max_workers=min(workers, len(sources))) as pool:
            return list(pool.map(task, sources))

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
        try:
            size=len(sequence)
        except OverflowError:
            raise ExecutionLimitError("range exceeds remaining execution step limit") from None
        if size > self.remaining:
            raise ExecutionLimitError("range exceeds remaining execution step limit")
        self.remaining -= size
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
                tree = Parser(lex(read_program(path))).block()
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

    def class_definition(self, name, base, fields, methods, scope):
        if base is not None and not isinstance(base, ArtinClass):
            raise ArtinError("extends expects a class")
        cls = ArtinClass(name, base, scope)
        inherited_fields = {field[0] for ancestor in base.ancestry() for field in ancestor.fields} if base else set()
        field_names = set(inherited_fields)
        for name_, annotation, constant, initializer in fields:
            if name_ in field_names or (base and base.candidates(name_)):
                raise ArtinError(f"duplicate or conflicting field '{name_}'")
            field_names.add(name_)
            cls.fields.append((name_, annotation, constant, initializer))
        for name_, params, types, ret, body in methods:
            if name_ in field_names:
                raise ArtinError(f"method '{name_}' conflicts with a field")
            if any(p in ("self", "super") for p in params):
                raise ArtinError("self and super cannot be method parameters")
            fn = Function(name_, params, body, scope, types, ret, cls)
            overloads = cls.methods.setdefault(name_, [])
            if any(old.signature() == fn.signature() for old in overloads):
                raise ArtinError(f"duplicate overload for method '{name_}'")
            overloads.append(fn)
        scope.declare(name, cls, constant=True)

    def method_scope(self, owner, instance):
        local = Scope(owner.closure)
        local.access_class = owner
        local.declare("self", instance, constant=True)
        local.declare("super", Super(instance, owner.base), constant=True)
        return local

    def evaluate_initializer(self, initializer, scope):
        return self.eval(initializer, scope)

    def instantiate(self, cls, values):
        constructors = cls.candidates("init")
        if constructors:
            chosen, _ = select_function(constructors, values, "init")
        elif values:
            raise ArtinError(f"{cls.name} expects 0 arguments")
        instance = ArtinObject(cls)
        for ancestor in reversed(list(cls.ancestry())):
            local = self.method_scope(ancestor, instance)
            for name, annotation, constant, initializer in ancestor.fields:
                if name in instance.fields:
                    raise ArtinError(f"field '{name}' was initialized more than once")
                value = self.evaluate_initializer(initializer, local)
                constraint = resolve_type(annotation, local)
                require_type(constraint, value, name)
                instance.fields[name] = value
                instance.owners[name] = ancestor
                instance.types[name] = constraint
                if constant:
                    instance.constants.add(name)
        if constructors:
            self.invoke(BoundMethod(instance, Overloads("init", [chosen])), values)
        return instance

    def invoke(self, callee, values):
        if isinstance(callee, ArtinClass):
            return self.instantiate(callee, values)
        bound = callee if isinstance(callee, BoundMethod) else None
        target = bound.overloads if bound else callee
        if isinstance(target, (Function, Overloads)):
            candidates = [target] if isinstance(target, Function) else target.functions
            fn, constraints = select_function(candidates, values, target.name)
            local = self.method_scope(fn.owner, bound.receiver) if bound else Scope(fn.closure)
            for name, value, constraint in zip(fn.params, values, constraints):
                local.declare(name, value)
                if constraint is not None:
                    if local.types is None:
                        local.types = {}
                    local.types[name] = constraint
            result_constraint = resolve_type(fn.return_type, fn.closure)
            try:
                self.block(fn.body, local)
            except Returned as returned:
                result = returned.value
            else:
                result = None
            require_type(result_constraint, result, f"{fn.name} return")
            if bound and fn.name == "init" and result is not None:
                raise ArtinError("constructor must return null")
            return result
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
                return member(self.eval(args[0], scope), args[1], scope)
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
                if self.debugger is not None:
                    self.debugger.stop(line, tag, scope)
                if tag == "show":
                    self.output(display(self.eval(args[0], scope)))
                elif tag == "expr":
                    self.eval(args[0], scope)
                elif tag in ("let", "assign"):
                    value = self.eval(args[1], scope)
                    (scope.declare if tag == "let" else scope.assign)(args[0], value)
                elif tag == "declare":
                    name, annotation, constant, expression = args
                    scope.declare(name, self.eval(expression, scope), annotation, constant)
                elif tag == "class":
                    self.class_definition(args[0], self.eval(args[1], scope), args[2], args[3], scope)
                elif tag == "setmember":
                    target = self.eval(args[0], scope)
                    value = self.eval(args[2], scope)
                    set_member(target, args[1], value, scope)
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
                    name, params, types, ret, body = args
                    define_function(scope, Function(name, params, body, scope, types, ret))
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
        elif tag == "declare":
            name, annotation, constant, value = args
            expr(value)
            emit("DECLARE", name, annotation, constant)
        elif tag == "class":
            name, base, fields, methods = args
            expr(base)
            emit("CLASS", name,
                 [[n, typ, constant, compile_expression(value)]
                  for n, typ, constant, value in fields],
                 [[n, params, types, ret, compile_block(body)]
                  for n, params, types, ret, body in methods])
        elif tag == "setmember":
            expr(args[0])
            expr(args[2])
            emit("SET_MEMBER", args[1])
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
            emit("FUNCTION_TYPED", args[0], args[1], args[2], args[3], compile_block(args[4]))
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

    def evaluate_initializer(self, initializer, scope):
        return self.execute(initializer, scope, expression=True)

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
        step = self.step
        trace = self.trace
        for instruction in code:
            op, line = instruction[0], instruction[1]
            try:
                step()
                if trace is not None:
                    trace(f"{scope.source or '<shell>'}:{line} {op} stack={len(stack)}")
                if op == "CONST":
                    stack.append(instruction[2])
                elif op == "LOAD":
                    stack.append(scope.get(instruction[2]))
                elif op == "LIST":
                    stack.append(take(instruction[2]))
                elif op == "TEXT_KEY":
                    stack.append(string(stack.pop()))
                elif op == "DICT":
                    vals = take(instruction[2] * 2)
                    stack.append(dict(zip(vals[::2], vals[1::2])))
                elif op == "INDEX":
                    key = stack.pop()
                    value = stack.pop()
                    stack.append(get_index(value, key))
                elif op == "MEMBER":
                    stack.append(member(stack.pop(), instruction[2], scope))
                elif op == "UNARY":
                    stack.append(unary(instruction[2], stack.pop()))
                elif op == "BINARY":
                    b = stack.pop()
                    a = stack.pop()
                    stack.append(binary(instruction[2], a, b))
                elif op == "SHORT":
                    a = boolean(stack.pop())
                    if instruction[2] == "and":
                        stack.append(a and boolean(self.execute(instruction[3], scope, True)))
                    else:
                        stack.append(a or boolean(self.execute(instruction[3], scope, True)))
                elif op == "CALL":
                    values = take(instruction[2])
                    stack.append(self.invoke(stack.pop(), values))
                elif op == "SHOW":
                    self.output(display(stack.pop()))
                elif op == "DROP":
                    stack.pop()
                elif op in ("LET", "ASSIGN"):
                    (scope.declare if op == "LET" else scope.assign)(instruction[2], stack.pop())
                elif op == "DECLARE":
                    scope.declare(instruction[2], stack.pop(), instruction[3], instruction[4])
                elif op == "SET_MEMBER":
                    target, value = take(2)
                    set_member(target, instruction[2], value, scope)
                elif op == "CLASS":
                    name, fields, methods = instruction[2:]
                    prepared = [[n, p, t, r, Bytecode(b)] for n, p, t, r, b in methods]
                    self.class_definition(name, stack.pop(), fields, prepared, scope)
                elif op == "SET_INDEX":
                    target, key, value = take(3)
                    set_index(target, key, value)
                elif op == "IF":
                    self.execute(instruction[2] if boolean(stack.pop()) else instruction[3], Scope(scope))
                elif op == "REPEAT":
                    for _ in range(repeat_count(stack.pop())):
                        step()
                        try:
                            self.execute(instruction[2], Scope(scope))
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif op == "FOR":
                    for item in iterable_snapshot(stack.pop()):
                        step()
                        local = Scope(scope)
                        local.declare(instruction[2], item)
                        try:
                            self.execute(instruction[3], local)
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif op == "WHILE":
                    while boolean(self.execute(instruction[2], scope, True)):
                        step()
                        try:
                            self.execute(instruction[3], Scope(scope))
                        except LoopContinue:
                            continue
                        except LoopBreak:
                            break
                elif op == "FUNCTION":
                    name, params, body = instruction[2:]
                    define_function(scope, Function(name, params, Bytecode(body), scope))
                elif op == "FUNCTION_TYPED":
                    name, params, types, ret, body = instruction[2:]
                    define_function(scope, Function(name, params, Bytecode(body), scope, types, ret))
                elif op == "IMPORT":
                    scope.declare(instruction[3], self.load_module(instruction[2], scope))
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
                        raise ArtinError(string(self.execute(instruction[2], scope, True)))
                elif op == "TRY":
                    try:
                        self.execute(instruction[2], Scope(scope))
                    except ExecutionLimitError:
                        raise
                    except ArtinError as error:
                        local = Scope(scope)
                        local.declare(instruction[3], str(error))
                        self.execute(instruction[4], local)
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
BYTECODE_VERSION = 2
BYTECODE_SCHEMA = {
    "CONST":("scalar",),"LOAD":("name",),"LIST":("count",),"TEXT_KEY":(),
    "DICT":("count",),"INDEX":(),"MEMBER":("name",),"UNARY":("unary",),
    "BINARY":("binary",),"SHORT":("logical","expression"),"CALL":("count",),
    "SHOW":(),"DROP":(),"LET":("name",),"ASSIGN":("name",),"SET_INDEX":(),
    "IF":("block","block"),"REPEAT":("loop",),"FOR":("name","loop"),
    "WHILE":("expression","loop"),"FUNCTION":("name","params","function"),
    "IMPORT":("text","name"),"RETURN":(),"BREAK":(),"CONTINUE":(),
    "RAISE":(),"ASSERT":("expression",),"TRY":("block","name","block"),
    "DECLARE":("name","annotation","bool"),"SET_MEMBER":("name",),
    "FUNCTION_TYPED":("name","params","annotations","annotation","function"),
    "CLASS":("name","fields","methods"),
}
EXPRESSION_OPS = {"CONST","LOAD","LIST","TEXT_KEY","DICT","INDEX","MEMBER","UNARY","BINARY","SHORT","CALL"}


def valid_bytecode_name(value):
    return isinstance(value,str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*",value) is not None and value not in KEYWORDS


def validate_annotation(value):
    if value is not None and value not in ("null", "class") and not valid_bytecode_name(value):
        raise ArtinError("invalid bytecode type annotation")


def validate_params(params, types=None):
    if not isinstance(params,list) or any(not valid_bytecode_name(v) for v in params) or len(set(params)) != len(params):
        raise ArtinError("invalid bytecode parameters")
    if types is not None:
        if not isinstance(types,list) or len(types) != len(params):
            raise ArtinError("invalid bytecode parameter annotations")
        for value in types:
            validate_annotation(value)


def validate_class_members(fields, methods, depth, budget):
    if not isinstance(fields,list) or not isinstance(methods,list):
        raise ArtinError("invalid bytecode class members")
    for entry in fields:
        if not isinstance(entry,list) or len(entry)!=4:
            raise ArtinError("invalid bytecode field")
        name, annotation, constant, initializer = entry
        if not valid_bytecode_name(name) or type(constant) is not bool:
            raise ArtinError("invalid bytecode field")
        validate_annotation(annotation)
        validate_bytecode(initializer, expression=True, depth=depth+1, budget=budget)
    for entry in methods:
        if not isinstance(entry,list) or len(entry)!=5:
            raise ArtinError("invalid bytecode method")
        name, params, types, ret, body = entry
        if not valid_bytecode_name(name):
            raise ArtinError("invalid bytecode method")
        validate_params(params, types)
        if types is None:
            raise ArtinError("invalid bytecode method parameter annotations")
        if any(name in ("self","super") for name in params):
            raise ArtinError("invalid bytecode method parameter")
        validate_annotation(ret)
        validate_bytecode(body, function=True, depth=depth+1, budget=budget)


def validate_bytecode(code, expression=False, loops=0, function=False, depth=0, budget=None):
    if depth > 150 or not isinstance(code, list):
        raise ArtinError("invalid bytecode block")
    if budget is None:
        budget=[MAX_INSTRUCTIONS]
    budget[0]-=len(code)
    if budget[0]<0:
        raise ArtinError("bytecode instruction limit exceeded")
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
                                  function or kind=="function", depth+1, budget)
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
                validate_params(value)
            elif kind == "annotation":
                validate_annotation(value)
            elif kind == "annotations":
                validate_params(args[1], value)
                if value is None:
                    raise ArtinError("invalid bytecode parameter annotations")
            elif kind == "bool":
                if type(value) is not bool: raise ArtinError("invalid bytecode boolean operand")
            elif kind in ("fields","methods"):
                pass
            elif kind == "unary" and value not in ("not","-","+"):
                raise ArtinError("invalid bytecode unary operator")
            elif kind == "binary" and value not in ("+","-","*","/","%","<",">","<=",">=","==","!="):
                raise ArtinError("invalid bytecode binary operator")
            elif kind == "logical" and value not in ("and","or"):
                raise ArtinError("invalid bytecode logical operator")
        if op == "CLASS":
            validate_class_members(args[1], args[2], depth, budget)
        if op in ("CONST","LOAD"):
            consumed, produced = 0, 1
        elif op in ("LIST","DICT","CALL"):
            consumed = args[0] * 2 if op=="DICT" else args[0] + (op=="CALL")
            produced = 1
        elif op in ("INDEX","BINARY"):
            consumed, produced = 2, 1
        elif op in ("TEXT_KEY","MEMBER","UNARY","SHORT"):
            consumed, produced = 1, 1
        elif op in ("SHOW","DROP","LET","ASSIGN","IF","FOR","REPEAT","RETURN","RAISE","ASSERT","DECLARE","CLASS"):
            consumed, produced = 1, 0
        elif op == "SET_INDEX":
            consumed, produced = 3, 0
        elif op == "SET_MEMBER":
            consumed, produced = 2, 0
        else:
            consumed, produced = 0, 0
        if height < consumed:
            raise ArtinError("bytecode stack underflow")
        height += produced-consumed
    if height != (1 if expression else 0):
        raise ArtinError("invalid bytecode stack balance")


def obvious_type(node, environment):
    tag, _, *args = node
    if tag == "literal":
        return type_name(args[0])
    if tag == "list":
        return "list"
    if tag == "dict":
        return "dictionary"
    if tag == "name":
        return environment.get(args[0], (None,False))[0]
    if tag == "unary":
        return "boolean" if args[0] == "not" else obvious_type(args[1], environment)
    if tag == "binary":
        op, left, right = args
        if op in ("and","or","==","!=","<",">","<=",">="):
            return "boolean"
        a,b = obvious_type(left,environment), obvious_type(right,environment)
        if a == b and a in ("text","list") and op == "+":
            return a
        if a in ("integer","decimal","number") and b in ("integer","decimal","number"):
            if op == "/": return "decimal"
            if "decimal" in (a,b): return "decimal"
            if "number" in (a,b): return "number"
            return "integer"
    return None


def check_static_types(statements, inherited=None, expected_return=None):
    """Conservative primitive-type diagnostics. Runtime checks remain authoritative."""
    env = dict(inherited or {})
    def check(expected, value, line, name):
        actual = obvious_type(value, env)
        if expected not in BUILTIN_TYPES or expected in ("any","object") or actual in (None,"any","number"):
            return
        if expected == actual or (expected == "number" and actual in ("integer","decimal")):
            return
        raise ArtinError(f"line {line}: static type check: '{name}' expects {expected}, got {actual}")
    for tag,line,*a in statements:
        if tag == "declare":
            name,annotation,constant,value = a
            check(annotation,value,line,name)
            env[name] = (annotation if annotation in BUILTIN_TYPES else None,constant)
        elif tag == "assign":
            if a[0] in env:
                annotation,constant = env[a[0]]
                if constant:
                    raise ArtinError(f"line {line}: static type check: cannot assign to constant '{a[0]}'")
                check(annotation,a[1],line,a[0])
            else:
                env[a[0]] = (None,False)
        elif tag == "return":
            check(expected_return,a[0],line,"return")
        elif tag == "fun":
            name,params,types,ret,body = a
            nested = dict(env)
            for param, annotation in zip(params,types):
                nested[param] = (annotation if annotation in BUILTIN_TYPES else None,False)
            check_static_types(body,nested,ret)
            env[name] = (None,False)
        elif tag == "class":
            name,base,fields,methods = a
            for fname,annotation,constant,initializer in fields:
                check(annotation,initializer,line,fname)
            for method,params,types,ret,body in methods:
                nested = dict(env)
                for param,annotation in zip(params,types):
                    nested[param] = (annotation if annotation in BUILTIN_TYPES else None,False)
                nested.pop("self",None)
                nested.pop("super",None)
                check_static_types(body,nested,ret)
            env[name] = ("class",True)
        elif tag == "if":
            check("boolean",a[0],line,"condition")
            check_static_types(a[1],env,expected_return)
            check_static_types(a[2],env,expected_return)
        elif tag == "while":
            check("boolean",a[0],line,"condition")
            check_static_types(a[1],env,expected_return)
        elif tag == "repeat":
            check("integer",a[0],line,"repeat count")
            check_static_types(a[1],env,expected_return)
        elif tag == "for":
            nested = dict(env)
            nested.pop(a[0],None)
            check_static_types(a[2],nested,expected_return)
        elif tag == "try":
            check_static_types(a[0],env,expected_return)
            nested = dict(env)
            nested[a[1]] = (None,False)
            check_static_types(a[2],nested,expected_return)
        elif tag == "import":
            env[a[1]] = (None,False)


def compile_source(source, check_types=False):
    try:
        tree = Parser(lex(source)).block()
        if check_types:
            check_static_types(tree)
        code = compile_block(tree)
        validate_bytecode(code)
        return code
    except RecursionError:
        raise ArtinError("maximum compilation depth exceeded") from None


def bytecode_document(code):
    return {"format":"ARTIN bytecode","version":BYTECODE_VERSION,"instructions":code}


def unique_json_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key]=value
    return result


def load_bytecode(source):
    if not isinstance(source,str) or len(source)>MAX_BYTECODE_BYTES:
        raise ArtinError("bytecode input limit exceeded or invalid input")
    try:
        document = json.loads(source, parse_constant=reject_json_constant, parse_float=finite_float,
                              object_pairs_hook=unique_json_object)
        if (not isinstance(document,dict) or document.get("format")!="ARTIN bytecode"
            or type(document.get("version")) is not int or document["version"] not in (1,BYTECODE_VERSION)):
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
            if file.is_symlink() or not file.resolve().is_relative_to(source):
                raise ArtinError("package sources cannot contain symbolic links or escape their root")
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
            manifest=read_manifest(entry)
            if manifest["name"]!=entry.name: raise ArtinError("installed package manifest does not match directory")
            results.append(manifest)
    return results


def source_fingerprint(folder):
    files = []
    for path in sorted(folder.rglob("*"), key=lambda p:p.relative_to(folder).as_posix()):
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            raise ArtinError("package contains symbolic link or path outside root")
        if path.is_file() and (path.suffix.lower()==".artin" or path==folder/PACKAGE_MANIFEST):
            files.append({"path":path.relative_to(folder).as_posix(),
                          "sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
    return files


def package_snapshot(root):
    result = []
    for manifest in list_packages(root):
        folder = root / PACKAGE_DIRECTORY / manifest["name"]
        if folder.is_symlink() or not folder.is_dir():
            raise ArtinError("invalid package directory")
        result.append({**manifest,"files":source_fingerprint(folder)})
    return {"format":1,"packages":result}

REGISTRY_RECORD = "artin.registry.json"


def registry_release(registry, name, version):
    name = package_name(name)
    if not isinstance(version,str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version):
        raise ArtinError("registry version must have the form major.minor.patch")
    registry = registry.resolve()
    parent = registry/name
    target = parent/version
    if parent.is_symlink() or target.is_symlink():
        raise ArtinError("registry release cannot contain symbolic links")
    return target


def publish_registry(registry, source):
    registry,source = registry.resolve(),source.resolve()
    if registry.is_relative_to(source) or source.is_relative_to(registry):
        raise ArtinError("registry and package source must be separate directories")
    manifest=read_manifest(source)
    target=registry_release(registry,manifest["name"],manifest["version"])
    if target.exists(): raise ArtinError("registry version already exists")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".artin-publish-",dir=registry) as temp:
        stage=Path(temp)
        install_package(stage,source)
        package=stage/PACKAGE_DIRECTORY/manifest["name"]
        record={**manifest,"format":1,"files":source_fingerprint(package)}
        (package/REGISTRY_RECORD).write_text(json.dumps(record,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        if target.exists() or target.is_symlink(): raise ArtinError("registry version already exists")
        package.rename(target)
    return manifest


def read_registry_release(registry,name,version):
    folder=registry_release(registry,name,version)
    if not folder.is_dir(): raise ArtinError("registry release not found")
    manifest=read_manifest(folder)
    if manifest["name"]!=name or manifest["version"]!=version:
        raise ArtinError("registry manifest does not match release path")
    record_path=folder/REGISTRY_RECORD
    if record_path.is_symlink(): raise ArtinError("registry record cannot be a symbolic link")
    try: record=json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError,ValueError) as error: raise ArtinError(f"cannot read registry record: {error}") from None
    if record!={**manifest,"format":1,"files":source_fingerprint(folder)}:
        raise ArtinError("registry release integrity mismatch")
    return folder,manifest


def list_registry(registry):
    registry=registry.resolve()
    if not registry.is_dir(): return []
    results=[]
    for name in sorted(registry.iterdir()):
        if name.name.startswith("."): continue
        if name.is_symlink(): raise ArtinError("registry contains symbolic link")
        if not name.is_dir(): continue
        for version in sorted(name.iterdir()):
            if version.is_symlink(): raise ArtinError("registry contains symbolic link")
            if version.is_dir() and (version/REGISTRY_RECORD).is_file():
                _,manifest=read_registry_release(registry,name.name,version.name)
                results.append(manifest)
    return results


def fetch_registry(root,registry,name,version):
    folder,manifest=read_registry_release(registry,name,version)
    return install_package(root,folder)


def write_package_lock(root):
    root = root.resolve()
    target = root / "artin.lock.json"
    if target.is_symlink():
        raise ArtinError("package lock cannot be a symbolic link")
    snapshot = package_snapshot(root)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)/"artin.lock.json"
        stage.write_text(json.dumps(snapshot,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        os.replace(stage,target)
    return target


def verify_package_lock(root):
    target = root / "artin.lock.json"
    if target.is_symlink():
        raise ArtinError("package lock cannot be a symbolic link")
    try:
        expected = json.loads(target.read_text(encoding="utf-8"))
    except (OSError,ValueError) as error:
        raise ArtinError(f"cannot read package lock: {error}") from None
    if expected != package_snapshot(root):
        raise ArtinError("package lock mismatch: installed packages have changed")
    return len(expected["packages"])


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
    native = sub.add_parser("native", help="compile the experimental typed subset to native C or executable")
    native.add_argument("file", type=Path)
    native.add_argument("-o", "--output", type=Path)
    native.add_argument("--emit-c", action="store_true")
    native.add_argument("--cc", help="GCC or Clang compiler executable")
    native.add_argument("--max-steps", type=int, default=1_000_000)
    native.add_argument("--heap-mib", type=int, default=64, help="native heap cap in MiB (1–1024)")
    debug = sub.add_parser("debug", help="interactively debug source statements")
    debug.add_argument("file", type=Path)
    debug.add_argument("-b", "--breakpoint", type=int, action="append", default=[])
    debug.add_argument("--max-steps", type=int, default=1_000_000)
    check = sub.add_parser("check", help="check source syntax and compilation")
    check.add_argument("file", type=Path)
    check.add_argument("--types", action="store_true", help="check statically identifiable primitive type errors")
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
    pkg_sub.add_parser("lock", help="record local package versions and source hashes")
    pkg_sub.add_parser("verify", help="verify installed sources against the package lock")
    publish = pkg_sub.add_parser("publish", help="publish a version to a local filesystem registry")
    publish.add_argument("directory", type=Path)
    publish.add_argument("--registry", type=Path, required=True)
    search = pkg_sub.add_parser("search", help="list local registry releases")
    search.add_argument("--registry", type=Path, required=True)
    fetch = pkg_sub.add_parser("fetch", help="install an exact version from a local registry")
    fetch.add_argument("name")
    fetch.add_argument("version")
    fetch.add_argument("--registry", type=Path, required=True)
    sub.add_parser("lsp", help="start the ARTIN language server on standard input/output")
    install = sub.add_parser("install", help="install the standalone Windows executable for the current user")
    install.add_argument("--vscode",action="store_true",help="also install the bundled VS Code extension")
    install.add_argument("--no-path",action="store_true",help="do not modify user PATH")
    interactive = sub.add_parser("shell", help="start the interactive console")
    interactive.add_argument("--max-steps", type=int, default=1_000_000)
    args = parser.parse_args(argv)
    max_steps = getattr(args, "max_steps", 1_000_000)
    if max_steps <= 0:
        parser.error("--max-steps must be positive")
    try:
        trace = (lambda message: print(message, file=sys.stderr)) if getattr(args,"trace",False) else None
        if args.command == "lsp":
            return lsp_serve(sys.stdin.buffer, sys.stdout.buffer, compile_source, lex, KEYWORDS)
        elif args.command == "install":
            install_release(VERSION,args.vscode,not args.no_path)
        elif args.command == "init":
            created = init_project(args.directory, args.name)
            print(f"Created project {created}")
        elif args.command == "pkg":
            if args.pkg_action == "publish":
                manifest=publish_registry(args.registry,args.directory)
                print(f"Published {manifest['name']} {manifest['version']}")
                return 0
            if args.pkg_action == "search":
                for manifest in list_registry(args.registry):
                    print(f"{manifest['name']} {manifest['version']}")
                return 0
            root = find_project(Path.cwd())
            if args.pkg_action == "fetch":
                manifest=fetch_registry(root,args.registry,args.name,args.version)
                print(f"Installed {manifest['name']} {manifest['version']}")
            elif args.pkg_action == "add":
                manifest = install_package(root, args.directory)
                print(f"Installed {manifest['name']} {manifest['version']}")
            elif args.pkg_action == "lock":
                print(f"Created {write_package_lock(root)}")
            elif args.pkg_action == "verify":
                print(f"Verified {verify_package_lock(root)} package(s)")
            else:
                for manifest in list_packages(root):
                    print(f"{manifest['name']} {manifest['version']}")
        elif args.command in (None, "shell"):
            shell(max_steps)
        elif args.command == "compile":
            output = args.output or args.file.with_suffix(".artc")
            if output.resolve() == args.file.resolve():
                raise ArtinError("bytecode output cannot overwrite source")
            code = compile_source(read_program(args.file))
            encoded=json.dumps(bytecode_document(code), ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(encoded)>MAX_BYTECODE_BYTES:
                raise ArtinError("compiled bytecode exceeds output limit")
            with tempfile.TemporaryDirectory(dir=output.resolve().parent) as directory:
                stage=Path(directory)/"program.artc"
                stage.write_bytes(encoded)
                os.replace(stage,output)
            print(f"Compiled {output}")
        elif args.command == "native":
            output = args.output or args.file.with_suffix(".c" if args.emit_c else (".exe" if os.name == "nt" else ".native"))
            if output.resolve() == args.file.resolve():
                raise ArtinError("native output cannot overwrite source")
            tree = Parser(lex(read_program(args.file))).block()
            build_native(tree, output, compiler=args.cc, emit_c=args.emit_c, max_steps=max_steps, heap_mib=args.heap_mib)
            print(f"Compiled {output}")
        elif args.command == "debug":
            source_path = args.file.resolve()
            tree = Parser(lex(read_program(source_path))).block()
            runtime = Runtime(step_limit=max_steps, source=source_path)
            runtime.loading.add(source_path)
            runtime.debugger = Debugger(source_path, display=display, breakpoints=args.breakpoint)
            runtime.block(tree, runtime.global_scope)
        elif args.command == "check":
            compile_source(read_program(args.file), check_types=args.types)
            print(f"OK: {args.file}")
        elif args.command == "exec":
            code = load_bytecode(read_program(args.file, MAX_BYTECODE_BYTES))
            run_bytecode(code, step_limit=max_steps, source_path=args.file, trace=trace)
        else:
            if trace and args.engine != "vm":
                raise ArtinError("instruction tracing requires the VM engine")
            run(read_program(args.file), step_limit=max_steps, source_path=args.file, engine=args.engine, trace=trace)
    except (OSError, UnicodeError, ArtinError, ValueError, RecursionError) as error:
        prefix = f"{args.file}: " if hasattr(args, "file") else ""
        print(f"ARTIN error: {prefix}{error}", file=sys.stderr)
        return 1
    except DebugQuit:
        print("Debug session ended.")
        return 0
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())

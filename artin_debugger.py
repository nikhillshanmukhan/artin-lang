"""Source-level, read-only debugger for the ARTIN tree interpreter."""
from pathlib import Path
import shlex


class DebugQuit(Exception):
    """Debugger cancellation must not be caught by an ARTIN try block."""


class Debugger:
    def __init__(self, source, *, display, input_fn=input, output=print, breakpoints=()):
        self.source = Path(source).resolve()
        self.display = display
        self.input = input_fn
        self.output = output
        self.breakpoints = set()
        for line in breakpoints:
            if type(line) is not int or line <= 0:
                raise ValueError("breakpoints must be positive line numbers")
            self.breakpoints.add((self.source, line))
        self.stepping = True
        self.cache = {}
        self.paths = {}

    def location(self, path, line):
        return f"{path}:{line}"

    def source_lines(self, path):
        if path not in self.cache:
            try:
                self.cache[path] = path.read_text(encoding="utf-8-sig").splitlines()
            except (OSError, UnicodeError):
                self.cache[path] = []
        return self.cache[path]

    def read_only_names(self, scope):
        names = {}
        while scope is not None:
            for name, val in scope.values.items():
                if name not in names:
                    names[name] = val
            scope = scope.parent
        return names

    def breakpoint(self, words, current):
        if len(words) == 1:
            path, raw = current, words[0]
        elif len(words) == 2:
            path, raw = Path(words[0]), words[1]
            if not path.is_absolute():
                path = self.source.parent / path
            path = path.resolve()
        else:
            raise ValueError("use break LINE or break FILE LINE")
        line = int(raw)
        if line <= 0:
            raise ValueError("line must be positive")
        return path, line

    def stop(self, line, tag, scope):
        raw_path = scope.source or self.source
        if raw_path not in self.paths:
            self.paths[raw_path] = Path(raw_path).resolve()
        path = self.paths[raw_path]
        if not self.stepping and (path, line) not in self.breakpoints:
            return
        self.output(f"Paused {self.location(path,line)} [{tag}]")
        lines = self.source_lines(path)
        if 1 <= line <= len(lines):
            self.output(f"  {lines[line-1].strip()}")
        while True:
            try:
                raw = self.input("(artin-db) ")
            except EOFError:
                raise DebugQuit() from None
            try:
                # Preserve literal Windows backslashes; quoted file names use
                # double quotes, stripped below.
                words = shlex.split(raw, posix=False)
                words = [w[1:-1] if len(w)>1 and w[0]==w[-1] and w[0] in ('"',"'") else w for w in words]
            except ValueError as exc:
                self.output(str(exc))
                continue
            command, *args = words or ["step"]
            if command in ("s","step") and not args:
                self.stepping = True
                return
            if command in ("c","continue") and not args:
                self.stepping = False
                return
            if command in ("q","quit") and not args:
                raise DebugQuit()
            if command in ("b","break","delete"):
                try:
                    point = self.breakpoint(args,path)
                except ValueError as exc:
                    self.output(str(exc))
                    continue
                if command=="delete":
                    self.breakpoints.discard(point)
                    self.output(f"Removed breakpoint {self.location(*point)}")
                else:
                    self.breakpoints.add(point)
                    self.output(f"Breakpoint {self.location(*point)}")
            elif command in ("breakpoints","bl") and not args:
                for point in sorted(self.breakpoints, key=lambda p:(str(p[0]),p[1])):
                    self.output(self.location(*point))
                if not self.breakpoints:
                    self.output("No breakpoints")
            elif command in ("p","print") and len(args)==1:
                names = self.read_only_names(scope)
                self.output(self.display(names[args[0]]) if args[0] in names else f"Unknown variable '{args[0]}'")
            elif command in ("locals","vars") and not args:
                for name,val in sorted(self.read_only_names(scope).items()):
                    if not callable(val):
                        self.output(f"{name} = {self.display(val)}")
            elif command in ("where","w") and not args:
                self.output(self.location(path,line))
            elif command in ("list","l") and not args:
                for n in range(max(1,line-3),min(len(lines),line+3)+1):
                    self.output(f"{'>' if n==line else ' '} {n:4} {lines[n-1]}")
            elif command in ("help","h","?") and not args:
                self.output("step | continue | break [FILE] LINE | delete [FILE] LINE | breakpoints | print NAME | locals | where | list | quit")
            else:
                self.output("Unknown command or arguments; type help.")

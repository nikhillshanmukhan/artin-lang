# ARTIN 0.2.0

**The Art of Programming**

ARTIN is an experimental general-purpose programming language. Its name combines April, Taurus and Nikhill. This first prototype has a standalone lexer, parser and interpreter implemented in Python, with no third-party dependencies.

## Getting started

Install Python 3.10 or later if it is missing. Extract this archive, then open a terminal in the extracted `ARTIN-v0.2.0` directory.

Windows PowerShell:

```powershell
py -3 artin.py --version
py -3 artin.py run examples/hello.artin
py -3 artin.py run examples/features.artin
.\artin.cmd run examples/hello.artin
```

If the Python launcher (`py`) is unavailable, replace `py -3` with `python`.

Linux or macOS:

```sh
python3 artin.py --version
python3 artin.py run examples/hello.artin
python3 artin.py run examples/features.artin
```

You can also invoke `./artin run examples/hello.artin` if the launcher has execute permission.

## Your first program

Save the following as `hello.artin` in the project folder and run it with `python artin.py run hello.artin` (or `python3` on Linux/macOS).

```text
name = "World"
show "Hello, " + name + "!"
```

Expected output:

```text
Hello, World!
```

## Language reference

ARTIN is case-sensitive. Each statement occupies a line. Blank lines, spaces and indentation are optional. Blocks start after a newline and finish with `end`. Comments start with `#`; they continue to the end of the line.

### Values and variables

```text
let age = 25
age = age + 1

name = "Artin"
active = true
empty = null
show age
show name
```

- Types: integer, decimal (floating point), text, boolean, null and function.
- `let name = expression` defines a variable in the current lexical scope. Duplicate declarations in the same scope are errors.
- `name = expression` updates the nearest existing variable or creates a variable in the current scope when no matching name exists.
- Function bodies, conditional branches and individual loop iterations have their own local scopes.
- Strings use double quotes and JSON-style escape sequences.
- Addition combines two numbers or two strings. Use `text(value)` when converting a number or boolean for string concatenation.

### Operators

From lowest to highest precedence:

| Operators | Purpose |
| --- | --- |
| or | Boolean OR (short-circuiting) |
| and | Boolean AND (short-circuiting) |
| not | Boolean negation |
| ==, != | Equality and inequality |
| <, <=, >, >= | Numeric comparisons |
| +, - | Addition and subtraction |
| *, /, % | Multiplication, division and modulo |
| Prefix +, - | Numeric unary signs |
| Function calls and parentheses | Calling and grouping |

Numeric comparisons accept numbers only. Logical expressions and conditions require booleans. Repeated binary operations associate left to right; Python-style chained comparisons are not supported. Integer division with `/` produces a floating-point result.

### Conditions

```text
let score = 72
if score >= 50
    show "Pass"
else
    show "Try again"
end
```

### Loops

```text
repeat 3 times
    show "ARTIN"
end

let count = 3
while count > 0
    show count
    count = count - 1
end
```

`repeat` requires a non-negative integer. `while` requires a boolean condition.

### Functions

```text
fun multiply(a, b)
    return a * b
end

show multiply(6, 7)
```

Functions support parameters, local variables, lexical closures and recursion. A function without a return statement returns null. Functions must be defined before they are called.

### Built-in functions

| Function | Purpose |
| --- | --- |
| text(value) | Convert a value to display text |
| num(value) | Convert numeric text to a decimal, or return an existing number |
| abs(number) | Absolute value |
| sqrt(number) | Square root |
| round(number) | Round to the nearest integer, ties to even |
| length(text) | String length in Unicode code points |

## Verification

From the extracted project folder, run:

```sh
python -m unittest discover -s tests -v
```

Use `py -3 -m unittest discover -s tests -v` on Windows if needed.

The automated tests cover language features, scoping, recursion, errors and the execution step limit. The included source examples have also been executed successfully on Python 3.12 in a Linux environment. Windows and macOS launchers have not been tested on those operating systems.

## Current limitations

This is a source interpreter, not a native-code compiler. It runs with Python installed. Network access, a debugger, AI integration and a package manager are future work. The language has no direct Python imports or shell execution. File I/O is available and uses the current process permissions. The step limit helps stop accidental infinite loops, but ARTIN is not a security sandbox and does not impose a comprehensive memory or output limit. Only run trusted programs.

The default execution limit is 1,000,000 interpreter steps. To adjust it, use:

```sh
python artin.py run examples/features.artin --max-steps 2000000
```

## Development roadmap

1. v0.2: collections, interactive shell, local modules and basic file I/O.
2. v0.3: expanded standard library and editor support.
3. Later: bytecode, performance improvements and native compilation research.

The roadmap and version labels are proposals, and the syntax is experimental. The MIT license applies to this release. Formal name clearance has not been performed.

## New in 0.2.0

### Lists and dictionaries

```text
items = [10, 20, 30]
append(items, 40)
items[0] = 5
show items[-1]

person = {"name": "Ada", "age": 25}
person["age"] = 26
show person["name"]

for item in items
    show item
end
```

Lists and text use zero-based indices; negative indices count from the end. Dictionary keys must be text. Collections are mutable and assigned by reference. List and dictionary equality compares contents; cyclic structures display a cycle marker. For loops iterate a snapshot of a list, string, or dictionary keys. The loop variable is local to each iteration. List addition concatenates lists.

### Input, file I/O and built-ins

| Function | Purpose |
|---|---|
| input(prompt) | Read a line of user input; prompt is optional |
| int(value) | Convert integer text or truncate a number towards zero |
| append(list, value) | Add a value to the list in place |
| keys(dictionary) | Return a list of dictionary keys |
| range(stop) / range(start, stop, step) | Generate a list of integers, excluding stop; step defaults to 1 |
| length(value) | Length of text, list or dictionary |
| upper(text), lower(text), trim(text) | Change case or remove surrounding whitespace |
| split(text, separator), join(separator, list) | Split text or join text values |
| replace(text, old, new) | Replace all occurrences of a substring |
| read_file(path) | Read UTF-8 text |
| write_file(path, text) | Write UTF-8 text, replacing existing contents |

File paths are relative to the working directory unless absolute. File writes overwrite existing contents. Only run programs you trust. No administrator privileges are needed.

### Modules

Save `helper.artin`:
```text
fun double(n)
    return n * 2
end
```

Save a second file in the same directory:
```text
import "helper.artin" as helper
show helper.double(5)
```

Import paths are resolved relative to the importing source file (the terminal working directory in the shell). A module executes once per runtime, has isolated globals and exposes its public bindings. Names beginning with an underscore and unchanged built-ins are private. Circular imports are rejected.

### Interactive shell

Run `artin shell` or `python artin.py shell`. Use the same statements as in a file. Variables persist between commands. Enter `end` to complete a block, `:cancel` to discard a pending block, or `:quit` to exit.

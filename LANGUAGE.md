# ARTIN 0.3.0

**The Art of Programming**

ARTIN is an experimental general-purpose programming language. Its name combines April, Taurus and Nikhill. This first prototype has a standalone lexer, parser and interpreter implemented in Python, with no third-party dependencies.

## Getting started

Install Python 3.10 or later if it is missing. Extract this archive, then open a terminal in the extracted `ARTIN-v0.3.0` directory.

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

This release includes a source interpreter and a bytecode compiler/VM. Native-code compilation is future work. The source version runs with Python installed, and the packaged Windows executable bundles the runtime. Network access, an interactive debugger, AI integration and a remote package registry are future work; a local package manager is available. The language has no direct Python imports or shell execution. File I/O is available and uses the current process permissions. The step limit helps stop accidental infinite loops, but ARTIN is not a security sandbox and does not impose a comprehensive memory or output limit. Only run trusted programs.

The default execution limit is 1,000,000 interpreter steps. To adjust it, use:

```sh
python artin.py run examples/features.artin --max-steps 2000000
```

## Development roadmap

1. v0.2: collections, interactive shell, local modules and basic file I/O.
2. v0.3: standard library, exception handling, bytecode VM, tracing and local package management.
3. Later: performance improvements, dependency resolution and native compilation research.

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

## New in 0.3.0

### Bytecode compiler and VM

The CLI runs source through the bytecode compiler and virtual machine by default. The original tree interpreter is still available for reference and compatibility.

```sh
artin run examples/advanced.artin
artin run examples/advanced.artin --engine tree
artin check examples/advanced.artin
artin compile examples/hello.artin -o examples/hello.artc
artin exec examples/hello.artc
artin run examples/hello.artin --trace
```

`compile` produces versioned JSON bytecode instructions in a portable .artc file. The loader validates instruction types, operands, control-flow context and stack balance before execution. This is VM bytecode, not native machine code. Local imports in compiled programs resolve relative to the compiled file, so keep it beside the original source or preserve its directory layout. Imports still read ARTIN module source at runtime.

Trace mode writes the file, line, opcode and stack depth to standard error. The instruction budget is shared by nested calls and modules. The VM counts its own instructions, so exact step-limit behavior differs from the tree interpreter. Neither engine is a security sandbox.

### Control flow and exceptions

```text
for n in range(10)
    if n == 2
        continue
    elif n == 5
        break
    else
        show n
    end
end

try
    assert 2 + 2 == 5, "Calculation failed"
catch message
    show message
end
```

`elif` adds an additional branch with a shared final `end`. `break` exits the innermost loop and `continue` moves to its next iteration. A function may use a bare `return` to return null.

`try` and `catch name` handle ARTIN runtime errors. The catch variable contains the error text. Use `raise "message"` to signal an error. Use `assert condition, "message"` to test a boolean condition. The message is optional. Syntax failures occur before execution and cannot be caught; the execution step limit also cannot be caught.

### Standard modules

Import modules using `import "std:math" as math`.

| Module | Exports |
| --- | --- |
| std:math | pi, e, sqrt, pow, floor, ceil, sin, cos, log |
| std:stats | sum, mean, median, min, max (numeric lists) |
| std:json | parse, stringify |
| std:random | integer(min, max), choice(list), decimal() |
| std:time | utc(), unix() |
| std:path | join(a,b), name(path), exists(path), is_file(path) |

Additional built-ins: `type(value)` returns the type name, `pop(list)` removes and returns the last value, `contains(collection,value)` checks membership (dictionary keys for dictionaries), and `sort(list)` creates a sorted numeric list without mutating the original.

### Projects and local packages

Create a project with a manifest and a first source file:

```sh
artin init demo
cd demo
artin run main.artin
```

Create another project or package in a separate folder (using `artin init toolbox`), set its `main.artin` to expose your functions, and install it into your application:

```sh
artin pkg add ../toolbox
artin pkg list
```

Inside your application's ARTIN program:

```text
import "pkg:toolbox" as toolbox
```

A manifest is a file named `artin.json` with a lowercase package name, a three-part version string, and a relative .artin entry path. Local source packages are copied into the project's `artin_packages` directory. Package installation copies only ARTIN source and the validated manifest, does not execute the package or overwrite an existing installation. A remote package registry and dependency resolution are not implemented in this release. Only install and import packages you trust.

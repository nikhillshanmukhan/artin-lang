# ARTIN 1.1.0

**The Art of Programming**

ARTIN is a general-purpose programming language. Its name combines April, Taurus and Nikhill. The language has a standalone lexer, parser and interpreter implemented in Python, with no third-party dependencies.

## Getting started

Install Python 3.10 or later if it is missing. Extract this archive, then open a terminal in the extracted `ARTIN-1.1.0` directory.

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

ARTIN is case-sensitive. Each statement occupies a line, except expressions inside matching parentheses, brackets or braces. Blank lines, spaces and indentation are optional. Blocks start after a newline and finish with `end`. Comments start with `#`; they continue to the end of the line.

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

This release includes a source interpreter and a bytecode compiler/VM. Experimental native compilation supports a documented subset. The source version runs with Python installed, and the packaged Windows executable bundles the runtime. A source debugger is included; AI integration and a hosted package registry are future work; a local package manager and HTTP/TCP networking are available. The language has no direct Python imports or shell execution. File I/O is available and uses the current process permissions. The step limit helps stop accidental infinite loops, but ARTIN is not a security sandbox and does not impose a comprehensive memory or output limit. Only run trusted programs.

The default execution limit is 1,000,000 interpreter steps. To adjust it, use:

```sh
python artin.py run examples/features.artin --max-steps 2000000
```

## Development roadmap

1. v0.2: collections, interactive shell, local modules and basic file I/O.
2. v0.3: standard library, exception handling, bytecode VM, tracing and local package management.
3. v0.4: object-oriented programming, constant bindings, optional annotations, overloading and primitive-type diagnostics.
4. v0.5: networking, database access, CSV, JSON, regex, date/time and encoding modules.
5. Later: performance improvements, dependency resolution and native compilation research.

The earlier roadmap is historical. The 1.x source compatibility baseline is documented in SPECIFICATION.md. The MIT license applies to this release. Formal name clearance has not been performed.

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


## New in 0.4.0

### Classes and objects

```text
class Person
    let name: text = "Unknown"

    fun init(name: text)
        self.name = name
    end

    fun greet(): text
        return "Hello, " + self.name
    end
end

person = Person("Ada")
show person.greet()
```

A class body contains `let` or `const` fields and `fun` methods. Calling the class creates an object, evaluates field initialization expressions individually for that object, and calls its `init` constructor. Constructors return null. Methods have an implicit constant `self` binding and may create new fields with `self.field = value`. Public existing fields may be changed from outside the class if they are not constant and their types permit the assignment. External callers cannot create undeclared fields. Objects compare by identity. A class binding is constant. Method names and declared fields must not conflict, including inherited fields.

### Inheritance

```text
class Student extends Person
    let grade: integer = 10

    fun init(name: text)
        super.init(name)
    end

    fun greet(): text
        return super.greet() + " from school"
    end
end

student = Student("Ada")
show student.greet()
show is_instance(student, Person)
```

Single inheritance uses `extends`. Base fields initialize before derived fields. Base methods and constructor overloads are inherited. Derived methods override matching signatures, and `super.method(...)` calls the base implementation. When overriding a constructor, call `super.init(...)` explicitly if its initialization is needed. Private members (names starting with an underscore) are accessible within their defining class only, not from callers or subclasses. This is language encapsulation, not a sandbox. An explicitly returned object or bound method can still be used by its recipient.

### Constants and optional types

```text
const tax_rate: number = 0.15
let name: text = "Ada"
let count: integer = 2

fun add(a: number, b: number): number
    return a + b
end
```

Annotations are optional. The supported built-in types are any, null, boolean, integer, decimal, number, text, list, dictionary, function, module, class, and object. A named ARTIN class (or an alias binding to a class) may also be used as an annotation; subclass instances satisfy the ancestor type. An integer is not a decimal, while number accepts either. A constant binding cannot be reassigned, but it does not deep-freeze a mutable list, dictionary or object. Existing typed bindings, function parameters, method parameters, fields and return types are checked at runtime.

Run `artin check file.artin --types` for optional conservative static checking of obvious primitive-type mismatches, known conditions and constant assignments. Calls and dynamic object members are not generally inferred by this checker. Runtime checks remain authoritative.

### Function and method overloading

```text
fun describe(value: integer): text
    return "Integer: " + text(value)
end

fun describe(value: text): text
    return "Text: " + value
end

show describe(42)
show describe("ARTIN")
```

Functions and methods can have multiple signatures with different arities or parameter types. The most specific compatible signature wins; a typed parameter is more specific than an untyped parameter, and a subclass type is more specific than its ancestor. If no signature matches, or more than one candidate is equally specific or incomparable, ARTIN raises an error. Return type alone does not distinguish signatures. Duplicate signatures are rejected.

### Bytecode compatibility and memory

The bytecode format version is now 2 and supports typed declarations and classes. Version 1 files from v0.3.0 remain readable in the new runtime for the older instruction set; v0.4 bytecode is not intended for older runtimes. Objects and cycles are managed through Python's garbage collector in both engines. A regression test checks that unreachable self-referential objects can be reclaimed. There is no ARTIN-owned garbage collector or complete resource sandbox yet.


## New in 0.5.0

ARTIN includes additional standard modules for application development. Import the desired module with `import "std:module" as alias`. The new functionality works with both the tree interpreter and the bytecode VM without syntax or bytecode format changes.

```text
import "std:csv" as csv
import "std:json" as json
import "std:regex" as regex
import "std:date" as date

rows = csv.records("name,score\nAda,85")
show rows[0]["name"]
show regex.match("[A-Za-z]+", rows[0]["name"]) != null
show date.add_days("2024-02-28", 1)
show json.stringify(rows)
```

The full API reference, limitations and examples are in [STANDARD_LIBRARY.md](STANDARD_LIBRARY.md).


## New in 0.6.0

The experimental `artin native` command generates portable C and invokes GCC or Clang for a subset of ARTIN. See [NATIVE.md](NATIVE.md). Native arithmetic uses signed 64-bit integers, checks overflow, and supports booleans, local variables and basic control flow. Unsupported constructs are rejected at compile time.

`std:task.parallel` executes independent source strings concurrently in separate VM instances with bounded worker counts and execution budgets. Results are returned in input order. `std:runtime.stats` reports execution step counts and process-wide GC counters. See [STANDARD_LIBRARY.md](STANDARD_LIBRARY.md).


## New in 0.7.0

The native compiler accepts typed top-level scalar functions (including recursion), UTF-8 text variables and homogeneous nonempty lists of integers, booleans or text. List indexing, mutation, concatenation, equality and for loops are supported. See [NATIVE.md](NATIVE.md) for the subset and limits.

Use `artin debug FILE` for statement-level stepping, breakpoints and read-only inspection of visible variables. See [DEBUGGER.md](DEBUGGER.md).


## New in 0.8.0

Native compilation accepts top-level classes with scalar fields, typed methods and constructors, homogeneous dictionaries, list append/pop, and dictionary key iteration. Native inheritance and dynamic mixed element types remain unsupported. See [NATIVE.md](NATIVE.md).

The stdio language server provides syntax/type diagnostics and completion suggestions, with a local VS Code client. See [EDITOR.md](EDITOR.md).

`artin pkg lock` writes `artin.lock.json` containing installed package identity and SHA-256 hashes of their source and manifest files. `artin pkg verify` compares the current installation against the lock and exits with an error if it differs. Run lock again intentionally after changing dependencies. This is a local integrity check, not a signature or registry.


## New in 0.9.0

Native compilation supports single inheritance from a previously declared base class, signature-preserving virtual method overrides, explicit `super.method()` calls, class-typed variables/parameters/returns, and 64-bit floating-point decimals. Replaced collection buffers and completed loop snapshots are reclaimed, and `--heap-mib` controls the native allocation ceiling. See [NATIVE.md](NATIVE.md).

Local registry commands publish, list and install exact release versions with source fingerprints. See [REGISTRY.md](REGISTRY.md).

The language server adds same-file definition navigation, declaration hover, completion kinds and a document outline. See [EDITOR.md](EDITOR.md).

## New in 1.0.0

Multiline grouped expressions, stronger validation and input limits, atomic bytecode writes, package path hardening, and official Windows release packaging. See [SPECIFICATION.md](SPECIFICATION.md) and [QUICKSTART.md](QUICKSTART.md). The native backend remains experimental.

## New in 1.1.0

VM dispatch and non-overloaded function calls are optimized. The native subset supports integer range, contains for matching scalar collections and text, abs, sqrt, and UTF-8 text iteration. Scope metadata is allocated on demand and private native iterator snapshots are freed on early returns. See [PERFORMANCE.md](PERFORMANCE.md).

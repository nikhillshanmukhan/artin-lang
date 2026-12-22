# ARTIN

**The Art of Programming**

ARTIN is a readable general-purpose programming language. The interpreter and bytecode virtual machine are implemented in Python. The project uses the MIT license.

## Example

```text
names = ["Ada", "Alex", "Sam"]

for name in names
    show "Hello, " + name
end
```

## Get started

ARTIN v1.1.0 works from source on Python 3.10 or later, with no external runtime packages.

```sh
python artin.py --version
python artin.py run examples/hello.artin
python artin.py run examples/collections.artin
python artin.py shell
python artin.py check examples/hello.artin
python artin.py check examples/objects.artin --types
python artin.py run examples/objects.artin
python artin.py compile examples/hello.artin -o hello.artc
python artin.py exec hello.artc
```

On Windows, you can use `py -3` in place of `python`.

### Standalone Windows executable

Download the Windows x64 ZIP from [GitHub releases](https://github.com/nikhillshanmukhan/artin-lang/releases), extract it and run `install.cmd` or `.\artin.exe --version`. Use `.\artin.exe install --vscode` to install optional local editor support. The packaged executable needs no Python installation.

To build from source instead, run `build-windows.cmd` from the source directory. Python and internet access are required once during the build. The script installs PyInstaller in a local isolated environment, builds `dist/artin.exe`, and smoke-tests the result. The finished executable includes the Python runtime.

Optionally run `install-windows.cmd` to install it to your Windows user profile, append its directory to your user PATH and install ARTIN language support for standard Visual Studio Code. Restart the terminal afterward.

```powershell
artin --version
artin run examples\hello.artin
artin shell
```

The included GitHub Actions workflow tests three operating systems and builds a Windows executable artifact on successful runs. The Windows executable contains ARTIN's interpreter and bytecode VM. The experimental native backend can also emit C or compile a supported subset using an installed GCC or Clang compiler.

## Current features

- Variables, arithmetic, text, booleans and null.
- Conditions, repeat, while, and for loops.
- Functions, closures and recursion.
- Lists, dictionaries and indexed assignment.
- User input, text manipulation, and UTF-8 file I/O.
- Local ARTIN modules with named imports.
- Interactive shell, syntax checks and instruction tracing.
- Bytecode compiler, virtual machine and portable .artc files.
- Loop control, elif, assertions and catchable runtime errors.
- Standard math, statistics, JSON, random, time and path modules.
- Project initialization and local source package management.
- Classes, objects, constructors, inheritance and private members.
- Constant bindings, typed variables, fields, parameters and return values.
- HTTP requests, TCP exchange and DNS resolution.
- SQLite queries and atomic transactions, CSV, JSON and regular expressions.
- UTC date/time utilities, text file operations and encoding.
- Function and method overloading by arity and type.
- Conservative optional static checking of known primitive types.
- Experimental native compilation for typed functions, single inheritance and virtual methods, decimals, strings, homogeneous lists and dictionaries.
- Bounded parallel tasks and runtime/garbage-collection diagnostics.
- Windows build scripts and VS Code syntax highlighting.

## Performance

See [PERFORMANCE.md](PERFORMANCE.md) for reproducible benchmarks against v1.0.0, Python and JavaScript, plus scope allocation measurements. Results are workload-specific.

## Native compilation (experimental)

With GCC or Clang available on PATH:

```sh
python artin.py native examples/native.artin -o demo
./demo
```

On Windows, use `artin native examples\native.artin -o demo.exe` and run `.\demo.exe`. To generate C without installing a compiler, use `--emit-c`. Native programs support checked 64-bit arithmetic, floating-point decimals, typed functions, UTF-8 text, classes with single inheritance, homogeneous lists and dictionaries. General ARTIN programs still use the interpreter or VM.

```sh
python artin.py run examples/parallel.artin
```

See [NATIVE.md](NATIVE.md) for the supported subset and performance considerations.

## Interactive debugger

```sh
python artin.py debug examples/native_functions.artin
```

Use `step`, `continue`, `break LINE`, `print NAME`, `locals`, `list` and `quit` at the debugger prompt. The debugger pauses before a source statement in the tree interpreter, including function bodies and imported source modules. See [DEBUGGER.md](DEBUGGER.md).

## VS Code language features

The local extension includes autocomplete, same-file definition navigation, hover information, document outline and live compile diagnostics via `artin lsp`. Run the Windows install script with VS Code support, restart VS Code, and open an .artin file. See [EDITOR.md](EDITOR.md) for source installations and configuration.

Project-local packages can now be fingerprinted with `artin pkg lock` and verified with `artin pkg verify`. These commands record installed package versions and SHA-256 source hashes. Local versioned registries support `pkg publish`, `pkg search` and `pkg fetch`; see [REGISTRY.md](REGISTRY.md). A hosted public service is not included.

## Documentation

See [QUICKSTART.md](QUICKSTART.md) for the tutorial, [SPECIFICATION.md](SPECIFICATION.md) for the 1.x compatibility policy, [CHANGELOG.md](CHANGELOG.md) for release history, and [LANGUAGE.md](LANGUAGE.md) for syntax and [STANDARD_LIBRARY.md](STANDARD_LIBRARY.md) for module APIs. Examples are in the examples directory.

## Development

```sh
python -m unittest discover -s tests -v
```

ARTIN 1.0 establishes a stable source-language compatibility baseline. Only run trusted programs. File, database and network operations use the process's permissions. The execution step limit does not bound every operation or provide a comprehensive sandbox. The compatibility policy covers documented source semantics and standard APIs, not internals or the experimental native subset. See [SECURITY.md](SECURITY.md). Full-language native compilation, a remote package registry and a full IDE are future work.

See CONTRIBUTING.md to contribute. Public license: MIT.

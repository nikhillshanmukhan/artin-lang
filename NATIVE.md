# Experimental native backend (v0.8.0)

ARTIN translates a statically checked subset of its syntax into C99, then uses an installed GCC or Clang compiler to generate a standalone native executable for the host platform. Native executables do not embed the Python interpreter.

## Commands

```sh
artin native examples/native_functions.artin -o demo
artin native examples/native_functions.artin --emit-c -o demo.c
artin native examples/native_functions.artin --cc gcc --max-steps 2000000 -o demo
```

On Windows use `-o demo.exe` and run `.\demo.exe`. GCC (for example MinGW-w64) or Clang must be on PATH. C emission needs no external compiler. The existing ARTIN Windows executable still contains the full interpreter and VM.

## Supported subset

- Signed 64-bit integers, booleans and UTF-8 text, with inferred fixed-type bindings or `integer`, `boolean`, `text`, `list` annotations. Variables are lexically scoped. Constant bindings cannot be reassigned.
- Checked integer addition, subtraction, multiplication, modulo, comparisons, unary operators and short-circuit boolean logic. Overflow and modulo by zero raise a line-numbered runtime error.
- Text concatenation, equality, Unicode code-point length and indexing (including negative indices). Embedded NUL characters are supported.
- Initially nonempty homogeneous lists of integers, booleans or text. List literals, aliasing, indexing, mutation, concatenation, equality, length, display, append/pop and for-loop snapshot iteration. Lists can become empty after popping. A constant list binding can still be mutated.
- If/elif/else, repeat and while, break and continue.
- Top-level named functions with explicit scalar parameter and return annotations. Self-recursion and calls to previously declared functions are supported. Function bodies may use their own locals, but cannot access top-level variable bindings or nested closures. Overloads, forward calls, mutual recursion, first-class function values and list parameters/returns are not supported. Each function must return a typed value; falling through reports a runtime error.
- Native execution budgets count statements and loop iterations, not individual VM instructions. The default is 1,000,000 ticks; `--max-steps` controls the compiled-in budget.

- Initially nonempty homogeneous dictionaries with text keys and scalar values. Lookup, insertion, replacement, length, key snapshots, equality and display. Dictionary iteration visits keys in insertion order.
- Top-level classes with explicitly typed scalar fields and typed methods (scalar or null return). Constructors are named `init` and must return null; the default constructor takes no arguments. Private underscore fields/methods are accessible only within their defining class. Const fields cannot be reassigned. Objects are reference values and equality compares identity. No inheritance, method overloading, class-typed arguments or fields, or nested classes in the native subset.

## Example

```text
fun factorial(n: integer): integer
    if n <= 1
        return 1
    end
    return n * factorial(n - 1)
end

let scores: list = [3, 5, 7]
scores[1] = factorial(3)
show scores
```

Output: `[3, 6, 7]`.

## Memory and limits

Scalar local values use C automatic storage. Text literals reference static storage; concatenated text and lists are allocated in a bounded process-owned arena, with a 64 MiB allocation ceiling and cleanup at process exit. Memory is not reclaimed during execution, so allocation-heavy loops can hit the limit. Recursion is limited to 256 active native function calls. The compiler rejects unsupported types or syntax; native runtime errors terminate with an explanatory message.

Inheritance, nested/heterogeneous collections, initially empty collection literals, class-typed parameters/fields, imports, floating point, exception handlers and other dynamic features are not yet supported. Use `artin run` or `artin compile` and `artin exec` for general ARTIN programs. VM integers can grow beyond 64 bits; native arithmetic is bounded.

The C compiler optimizes at `-O2`. Speed depends on the program, compiler and machine. Native executables are platform-specific and differ from portable .artc bytecode. The step and allocation budgets are not a security sandbox; compile and execute trusted source only.

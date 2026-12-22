# Experimental native backend (v0.6.0)

ARTIN can translate a statically checked subset of its syntax into C99, then use an installed GCC or Clang compiler to generate a standalone native executable for the host platform. It does not package a Python interpreter into native programs.

## Commands

```sh
artin native examples/native.artin -o demo
artin native examples/native.artin --emit-c -o demo.c
artin native examples/native.artin --cc gcc --max-steps 2000000 -o demo
```

On Windows use `-o demo.exe` and run `.\demo.exe`. GCC (for example MinGW-w64) or Clang must be on PATH. C emission needs no external compiler. The existing Windows executable still contains the full ARTIN interpreter and VM.

## Supported subset

- Signed 64-bit integers, booleans, and literal text in `show`.
- Inferred fixed-type bindings, `let` and `const` with optional `integer` or `boolean` annotation. Variables are lexically scoped.
- Addition, subtraction, multiplication, modulo, comparisons, unary plus/minus, boolean logic and short-circuit evaluation. Overflow and modulo by zero raise a line-numbered runtime error. Modulo follows ARTIN's sign convention.
- If/elif/else, repeat and while, break and continue. Non-negative repeat counts are required.
- Native execution budgets count statements and loop iterations, not individual VM instructions. The default is 1,000,000 ticks; `--max-steps` controls the compiled-in budget.

Function calls, functions, classes, imports, collections, floating-point division, text variables and other dynamic language features are not supported by this backend. The compiler rejects them explicitly. Use `artin run` or `artin compile` and `artin exec` for the general language. Native integers are bounded, whereas VM integers can grow beyond 64 bits.

The native backend stores scalar local values in C automatic storage and needs no ARTIN heap or garbage collector for this subset. C optimization is enabled via `-O2`. Speed depends on the program, compiler and machine; it is not guaranteed for arbitrary ARTIN code. Native executables are platform-specific and are not the portable ARTIN .artc bytecode format.

## Example

```text
let total: integer = 0
let n: integer = 1
repeat 10000 times
    total = total + n
    n = n + 1
end
show total
```

Output: 50005000.

Only compile and execute trusted programs. The step budget is not a complete sandbox.

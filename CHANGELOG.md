# ARTIN changelog

## 1.1.0

- Faster VM dispatch and single-candidate calls; iterative lexical lookup and compact scopes.
- Native integer range, membership tests for supported types, abs, sqrt and UTF-8 text iteration.
- Reclaim private native iterator snapshots on early return, including nested loops.
- Reproducible benchmarks and measured comparison with v1.0, Python and JavaScript.
- Existing bytecode format and source compatibility maintained. Native remains experimental.

## 1.0.0

- Stable source-language compatibility baseline and consolidated specification.
- Multiline grouping in expressions, collections and function signatures.
- Bounded source and bytecode reads, token and nested instruction budgets, duplicate-key rejection, and stricter execution quota validation.
- Atomic bytecode writes and stronger local package path validation.
- Standalone Windows per-user installer, versioned release bundles, source archives and SHA-256 checksums.
- Quick start, security policy and compatibility documentation.
- Expanded regression tests; native backend remains experimental.

## Earlier releases

- 0.9.0: native inheritance, decimal support, local versioned package registry and editor improvements.
- 0.8.0: native classes and dictionaries, language server and package locks.
- 0.7.0: native typed scalar functions, text and lists; source debugger.
- 0.6.0: experimental C backend, parallel tasks and runtime statistics.
- 0.5.0: networking, SQLite, CSV, regex, date/time and encoding modules.
- 0.4.0: classes, inheritance, typed bindings, constants and overloads.
- 0.3.0: bytecode VM, exceptions, standard modules and local packages.
- 0.2.0: collections, modules, file I/O and interactive shell.
- 0.1.0: initial lexer, parser and interpreter.

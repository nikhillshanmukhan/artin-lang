# ARTIN 1.0 language specification

This document defines the compatibility baseline for the source language and bytecode VM. [LANGUAGE.md](LANGUAGE.md) describes the syntax and semantics in detail; [STANDARD_LIBRARY.md](STANDARD_LIBRARY.md) defines the standard APIs.

## Source and execution

Source files use UTF-8 (an optional BOM is accepted), with the extension .artin. Keywords and names are case-sensitive. A newline ends a statement except inside matching parentheses, brackets or braces. Comments begin with # outside string literals. Indentation is conventional, not semantic; blocks end with the keyword end. Matching delimiters are required.

The default CLI engine is the VM; the tree engine is available for debugging and comparison. Both engines implement the same source constructs. Values include integers, floating-point decimals, text, booleans, null, functions, lists, dictionaries and objects. Conditions require booleans; and/or short-circuit. Numeric operations and string concatenation are as defined in the language reference. Lists and dictionaries are mutable; const prevents rebinding, not deep mutation.

Declarations with let bind in the current lexical scope; assignment updates the nearest existing binding or creates one in the current scope. Functions capture lexical scope; branches and loop iterations create local scopes. Optional type annotations are enforced at runtime; the optional static checker is conservative and is not a proof of type safety. Functions and methods support overloads based on arity and types. Classes support single inheritance, constructors, methods, fields, and underscore-prefixed private members.

Local source modules and named imports, standard modules, and project-local dependencies are supported. The debugger uses the source interpreter. Error messages include source context where available. Ordinary runtime errors can be caught; exhausted execution quotas are fatal.

## Resource limits and bytecode

The CLI reads at most 8 MiB per source file and 32 MiB per bytecode file. Python embedding APIs check input string length in characters. Source token count and nested bytecode instruction count are capped at 250,000 each (excluding the lexer end markers). Runtime defaults to one million execution steps; use --max-steps with a positive integer to customize. These are defensive limits, not comprehensive CPU or memory guarantees.

The portable .artc document is JSON containing format, version and instructions. Version 2 is emitted; valid version 1 documents using the older instruction set remain accepted. Duplicate JSON keys, malformed instructions and invalid nested blocks are rejected. Bytecode is validated before execution. It is not safe to execute arbitrary or untrusted programs simply because validation passes.

## 1.x compatibility policy

ARTIN 1.0 establishes the stable source-language baseline. Future 1.x releases should preserve valid 1.0 source programs and documented standard-library interfaces; additions must avoid breaking existing valid programs. Bug fixes, security fixes, stricter rejection of invalid input and documented resource limits may change behavior. Breaking source changes belong in a new major release. Keep source files alongside bytecode for future recompilation; binary representation, exact error wording, precise step counts, and implementation internals are not stable APIs.

The C-generating native backend is an experimental subset, not the full language. It has different numeric and allocation limits and is excluded from this compatibility guarantee. The local registry has no hosted service. Editor tooling is local and experimental; the VS Code extension is not a Marketplace publication.

ARTIN is open source under the MIT license. See [SECURITY.md](SECURITY.md) for the trust model.

# ARTIN 1.0.0 — The Art of Programming

The first stable source-language release establishes a 1.x compatibility baseline. It includes the interpreter, bytecode compiler and VM, object-oriented language, standard modules, debugger, project-local packages, and local editor integration. New in 1.0: multiline expressions, input and bytecode validation limits, atomic bytecode writes, stronger package path checks, and a standalone Windows installer.

**Windows x64:** download and extract the Windows ZIP, then run install.cmd or run artin.exe directly. Python is not required. For VS Code integration, run artin.exe install --vscode from the extracted directory. Reopen your terminal, then run artin --version.

**Linux and macOS:** download the source ZIP and run python3 artin.py --version (Python 3.10 or later). No standalone Linux or macOS binaries are included.

The release includes SHA256SUMS.txt for integrity verification. Windows executables are unsigned. Native compilation remains experimental and requires GCC or Clang for executable generation. The local registry is not a hosted package service; ARTIN is not a sandbox and has not undergone an independent security audit.

See SPECIFICATION.md, QUICKSTART.md, CHANGELOG.md and SECURITY.md in the bundle. MIT license.

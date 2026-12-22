# ARTIN 1.1.0 — Performance

ARTIN 1.1 improves VM dispatch, non-overloaded calls and memory usage in lexical scopes without changing portable bytecode format 2. The experimental native backend adds integer range, contains, abs, sqrt and UTF-8 text iteration; early returns now reclaim private iterator snapshots.

One measured Linux microbenchmark (60,000 integer loop/function calls) found the VM took about 34% less wall time than version 1.0. A separate 50,000-scope allocation benchmark recorded about 59.5% lower Python traced peak allocation. These are workload-specific results, not general performance guarantees. See PERFORMANCE.md and the source benchmark scripts for details.

**Windows x64:** extract the Windows ZIP and run install.cmd, or run artin.exe directly. Python is not required. Optional VS Code integration: artin.exe install --vscode. Reopen your terminal and run artin --version.

**Linux/macOS:** extract the source ZIP, then run python3 artin.py --version with Python 3.10+. Standalone Linux/macOS binaries are not included.

SHA256SUMS.txt is included. Windows binaries are unsigned. The native backend is still a subset; full tracing GC and a hosted registry remain future work. ARTIN is not a sandbox and has not undergone an independent security audit. MIT license.

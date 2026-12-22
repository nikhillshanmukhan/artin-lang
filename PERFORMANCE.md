# ARTIN 1.1.0 performance

## Reproduce the benchmark

From a source checkout, run:

```sh
python benchmarks/benchmark.py --iterations 60000 --repeats 3
python benchmarks/scope_memory.py
```

For an earlier source checkout at a separate path, add --baseline PATH to benchmark.py and --source PATH to scope_memory.py. Python is required; Node.js and a C compiler are optional. The timing script verifies every program's output, performs one warm-up, and reports the median of three subsequent process executions. It measures end-to-end wall time, including startup and parsing for interpreted programs. Native C compilation is timed separately. It is not a comprehensive language benchmark.

## Measured results

One Linux x86-64 environment, CPython 3.12.16, Node.js 24.24.0, GCC 14.2.0. Integer loop with 60,000 iterations and a typed function call per iteration; all implementations returned 2,879,664.

| Engine | Median seconds |
| --- | ---: |
| ARTIN v1.0.0 VM | 0.830892 |
| ARTIN v1.1.0 VM | 0.551815 |
| ARTIN v1.1.0 tree | 0.563747 |
| Python | 0.018976 |
| JavaScript (Node.js) | 0.074579 |
| ARTIN v1.1.0 native | 0.001154 |

The VM took about 34% less time (1.51x speedup) on this workload. Native compilation took 0.255 seconds separately; the tiny native execution time includes process startup and can benefit from C compiler optimization. Python and Node.js used the same loop and function algorithm. These results do not establish general superiority over any language and are sensitive to hardware, versions and workloads. Raw results: benchmarks/results-v1.1.0.json.

## Memory

The scope benchmark uses tracemalloc to measure 50,000 simultaneously live scopes, each with one untyped variable, in separate Python processes. Peak traced allocation: 35,645,800 bytes in 1.0.0 and 14,443,600 bytes in 1.1.0 (about 59.5% lower). This is a synthetic allocation test, not overall process RSS or an application-wide memory saving. The tree and VM runtimes continue to use Python's garbage collector.

Native private list/dictionary iterator snapshots are now released when returning early from nested loops, as well as on normal loop exit. Original heap objects and text remain process-owned until exit; a general tracing native garbage collector is not yet implemented. The native heap limit remains configurable.

## Runtime changes

- Direct instruction indexing avoids allocating a temporary operand list per VM instruction.
- Single-candidate function calls skip overload ranking machinery while preserving dynamic annotation checks.
- Slotted scope records and lazy type/constant metadata reduce allocations; parent lookup is iterative.
- Portable bytecode format remains version 2; old bytecode and trace/step accounting remain supported.

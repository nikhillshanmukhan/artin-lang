"""Measure Python allocation peak for 50,000 simultaneously live untyped ARTIN scopes."""
import argparse
import importlib
from pathlib import Path
import sys
import tracemalloc

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve()))
    artin = importlib.import_module("artin")
    tracemalloc.start()
    scopes = [artin.Scope() for _ in range(50000)]
    for scope in scopes:
        scope.declare("value", 1)
    _, peak = tracemalloc.get_traced_memory()
    print(f"{artin.VERSION}: {peak} bytes peak for {len(scopes)} scopes")

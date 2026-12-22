"""Reproducible end-to-end ARTIN/Python/JavaScript/native microbenchmark."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def measure(command, expected, repeats):
    samples = []
    for _ in range(repeats + 1):  # first run is an untimed warm-up
        start = time.perf_counter()
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=True, timeout=120)
        elapsed = time.perf_counter() - start
        if result.stdout.strip() != str(expected):
            raise RuntimeError(f"unexpected benchmark result: {command}: {result.stdout!r}")
        samples.append(elapsed)
    return round(statistics.median(samples[1:]), 6)


def benchmark(iterations, repeats, baseline=None):
    expected = sum((i * 3) % 97 for i in range(iterations))
    result = {"iterations": iterations, "repeats": repeats, "expected": expected,
              "platform": platform.platform(), "python": platform.python_version(),
              "seconds": {}, "native_build_seconds": None}
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        art = root / "work.artin"
        art.write_text(f"""fun value(i: integer): integer
    return (i * 3) % 97
end
total = 0
i = 0
while i < {iterations}
    total = total + value(i)
    i = i + 1
end
show total
""", encoding="utf-8")
        py = root / "work.py"
        py.write_text(f"def value(i):\n    return (i * 3) % 97\ntotal = 0\ni = 0\nwhile i < {iterations}:\n    total += value(i)\n    i += 1\nprint(total)\n", encoding="utf-8")
        js = root / "work.js"
        js.write_text(f"function value(i) {{ return (i * 3) % 97; }}\nlet total=0,i=0;\nwhile(i<{iterations}){{total+=value(i);i++;}}\nconsole.log(total);\n", encoding="utf-8")
        budget = str(30 * iterations + 10000)
        cli = [sys.executable, str(ROOT/"artin.py")]
        commands = {
            "ARTIN VM": cli + ["run", str(art), "--max-steps", budget],
            "ARTIN tree": cli + ["run", str(art), "--engine", "tree", "--max-steps", budget],
            "Python": [sys.executable, str(py)]
        }
        if baseline:
            commands["ARTIN baseline VM"] = [sys.executable, str(baseline/"artin.py"), "run", str(art), "--max-steps", budget]
        if shutil.which("node"):
            commands["JavaScript (Node.js)"] = ["node", str(js)]
            result["node"] = subprocess.check_output(["node", "--version"], text=True).strip()
        compiler = next((name for name in ("cc", "gcc", "clang") if shutil.which(name)), None)
        if compiler:
            executable = root / ("work.exe" if os.name == "nt" else "work")
            start = time.perf_counter()
            subprocess.run(cli + ["native", str(art), "--cc", compiler, "--max-steps", budget, "-o", str(executable)],
                           check=True, capture_output=True, timeout=120)
            result["native_build_seconds"] = round(time.perf_counter()-start, 6)
            commands["ARTIN native"] = [str(executable)]
            result["compiler"] = subprocess.check_output([compiler, "--version"], text=True).splitlines()[0]
        for name, command in commands.items():
            result["seconds"][name] = measure(command, expected, repeats)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--baseline", type=Path, help="path to a previous ARTIN source checkout")
    args = parser.parse_args()
    if not 1<=args.iterations<=1000000 or not 1<=args.repeats<=15:
        parser.error("iterations must be 1–1000000 and repeats 1–15")
    print(json.dumps(benchmark(args.iterations, args.repeats, args.baseline.resolve() if args.baseline else None), indent=2))

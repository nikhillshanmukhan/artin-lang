import gc
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import weakref

import artin
from artin_native import build_native, NativeError, CEmitter

COMPILER = next((name for name in ("cc", "gcc", "clang") if shutil.which(name)), None)


class RuntimePerformanceTests(unittest.TestCase):
    def test_scope_metadata_lazy_and_weakref(self):
        scope = artin.Scope()
        self.assertIsNone(scope.types)
        self.assertIsNone(scope.constants)
        scope.declare("a", 1)
        self.assertIsNone(scope.types)
        self.assertIsNone(scope.constants)
        scope.declare("b", 2, "integer", True)
        self.assertEqual(scope.types, {"b": "integer"})
        self.assertEqual(scope.constants, {"b"})
        with self.assertRaises(artin.ArtinError):
            scope.assign("b", 3)
        ref = weakref.ref(scope)
        del scope
        gc.collect()
        self.assertIsNone(ref())

    def test_deep_scope_lookup_iterative(self):
        root = artin.Scope()
        root.declare("x", 1)
        local = root
        for _ in range(2000):
            local = artin.Scope(local)
        self.assertEqual(local.get("x"), 1)
        local.assign("x", 2)
        self.assertEqual(root.get("x"), 2)

    def test_single_function_type_check_and_overload(self):
        program = """fun f(x: integer): integer
    x = x + 1
    return x
end
show f(3)
fun f(x: text): text
    return x + "!"
end
show f("a")
"""
        for engine in ("tree", "vm"):
            output=[]
            artin.run(program, engine=engine, output=output.append)
            self.assertEqual(output, ["4", "a!"])
            with self.assertRaisesRegex(artin.ArtinError, "no matching overload"):
                artin.run('fun f(x: integer): integer\n return x\nend\nf("a")',engine=engine)
            with self.assertRaisesRegex(artin.ArtinError, "expects integer"):
                artin.run('fun f(x: integer): integer\n x = "a"\n return x\nend\nf(1)',engine=engine)

    def test_trace_and_step_accounting(self):
        program = "show 1 + 2\n"
        code = artin.compile_source(program)
        trace, output = [], []
        runtime = artin.VirtualMachine(output=output.append, trace=trace.append, step_limit=4)
        runtime.block(code,runtime.global_scope)
        self.assertEqual(output,["3"])
        self.assertEqual(runtime.remaining,0)
        self.assertEqual([line.split()[1] for line in trace],["CONST","CONST","BINARY","SHOW"])
        with self.assertRaises(artin.ExecutionLimitError):
            artin.run_bytecode(code, step_limit=3)

    def test_v1_bytecode_format_preserved(self):
        code = artin.compile_source("show 1\n")
        self.assertEqual(artin.bytecode_document(code)["version"],2)
        out=[]
        artin.run_bytecode(artin.load_bytecode(json.dumps(artin.bytecode_document(code))),output=out.append)
        self.assertEqual(out,["1"])


@unittest.skipUnless(COMPILER, "C compiler unavailable")
class NativePerformanceTests(unittest.TestCase):
    def execute(self, source, *, heap=64, steps=1000000):
        with tempfile.TemporaryDirectory() as folder:
            import os
            exe = Path(folder)/("test.exe" if os.name=="nt" else "test")
            build_native(artin.Parser(artin.lex(source)).block(), exe, compiler=COMPILER, heap_mib=heap, max_steps=steps)
            return subprocess.run([str(exe)], capture_output=True, text=True, encoding="utf-8", timeout=10)

    def equivalent(self, source, **kwargs):
        expected=[]
        artin.run(source,engine="vm",output=expected.append)
        result=self.execute(source,**kwargs)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),expected)

    def test_new_example(self):
        self.equivalent((Path(__file__).resolve().parents[1]/"examples/native_performance.artin").read_text(encoding="utf-8"))

    def test_ranges(self):
        self.equivalent("show range(5)\nshow range(5, 1, -2)\nshow range(1, 5, -1)\nshow range(0)\nshow range(-9223372036854775808, -9223372036854775806)\n")

    def test_range_errors(self):
        for program in ("show range(1,2,0)","show range(-9223372036854775808,9223372036854775807)"):
            result=self.execute(program,steps=100)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("range",result.stderr)

    def test_text_iteration_snapshot_and_continue(self):
        self.equivalent('''word = "Aé🙂"
for ch in word
    word = "changed"
    if ch == "é"
        continue
    end
    show ch
end
show word
''')

    def test_contains_and_numeric(self):
        self.equivalent('''show contains(["a", "é"], "é")
show contains([true], false)
show contains([1.5, 2.0], 2.0)
show contains({"a": 1}, "z")
show contains("é🙂", "🙂")
show contains("x", "")
show abs(-2.5)
show sqrt(4)
''')

    def test_return_releases_nested_iterator_snapshots(self):
        # The original lists remain process-owned, but private iterator copies
        # must be freed on early return from both nested loops.
        self.equivalent('''fun first(): integer
    a = range(250)
    b = range(250)
    for x in a
        for y in b
            return x + y
        end
    end
    return -1
end
i = 0
repeat 100 times
    i = i + first()
end
show i
''',heap=1)

    def test_builtin_errors(self):
        for source in ("show sqrt(-1)", "show abs(-9223372036854775808)"):
            self.assertNotEqual(self.execute(source).returncode,0)


if __name__ == "__main__":
    unittest.main()

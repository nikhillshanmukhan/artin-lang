import json
import http.server
import threading
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from artin import ArtinError, ExecutionLimitError, Parser, lex, run, main
from artin_native import CEmitter, NativeError, build_native

COMPILER = next((name for name in ("cc", "gcc", "clang") if shutil.which(name)), None)


def tree(source):
    return Parser(lex(source)).block()


class NativeTests(unittest.TestCase):
    def native(self, source, steps=1000000):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / ("out.exe" if os.name == "nt" else "out")
            build_native(tree(source), target, compiler=COMPILER, max_steps=steps)
            return subprocess.run([str(target)], capture_output=True, text=True, encoding="utf-8", timeout=10)

    def test_c_source(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "test.c"
            build_native(tree('show "100% safe"\nshow 42'), target, emit_c=True)
            self.assertIn("int main(void)", target.read_text())
            self.assertIn("INT64_C(42)", target.read_text())

    def test_reject_unsupported(self):
        for source in ['show [1,true]', 'show null + 1', 'show [1,1.5]', 'import "std:math" as m',
                       'fun f()\nreturn 1\nend', 'show missing', 'let x: integer = true',
                       'const x = 1\nx = 2', 'x = 1\nx = true', 'show 9223372036854775808',
                       'if 1\nshow 1\nend', 'let n = 1\nlet n = 2']:
            with self.subTest(source=source), self.assertRaises(NativeError):
                CEmitter().generate(tree(source), 1000)

    def test_scope(self):
        with self.assertRaisesRegex(NativeError, "undefined"):
            CEmitter().generate(tree('if true\nlet a = 1\nend\nshow a'), 1000)

    def test_step_limit_validation(self):
        for steps in (0, -1, 2**64):
            with self.assertRaises(NativeError):
                CEmitter().generate(tree('show 1'), steps)

    @unittest.skipUnless(COMPILER, "GCC or Clang is not installed")
    def test_native_matches_vm(self):
        source = '''let total: integer = 0
let n: integer = 0
repeat 10 times
    n = n + 1
    if n == 5
        continue
    end
    if n > 8
        break
    end
    total = total + n
end
show total
show -7 % 3
show 7 % -3
show true and not false
show false and (1 % 0 == 0)
show -9223372036854775808
show "100% \\"ARTIN\\""
'''
        expected = []
        run(source, expected.append, engine="vm")
        result = self.native(source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), expected)

    @unittest.skipUnless(COMPILER, "GCC or Clang is not installed")
    def test_native_while_and_shadow(self):
        result = self.native('x = 3\nwhile x > 0\nlet y = x\nshow y\nx = x - 1\nend\nshow x')
        self.assertEqual(result.stdout.splitlines(), ["3","2","1","0"])

    @unittest.skipUnless(COMPILER, "GCC or Clang is not installed")
    def test_overflow(self):
        for expression in ("9223372036854775807 + 1", "-9223372036854775808 - 1",
                           "3037000500 * 3037000500", "-9223372036854775808 * -1",
                           "-(-9223372036854775808)", "-9223372036854775808 * 2"):
            with self.subTest(expression=expression):
                result = self.native("show " + expression)
                self.assertEqual(result.returncode, 1)
                self.assertIn("integer overflow", result.stderr)

    @unittest.skipUnless(COMPILER, "GCC or Clang is not installed")
    def test_native_runtime_errors(self):
        for source, error in [('show 7 % 0','modulo by zero'),('repeat -1 times\nend','negative'),
                              ('while true\nend','step limit')]:
            with self.subTest(source=source):
                result = self.native(source, 100)
                self.assertEqual(result.returncode, 1)
                self.assertIn(error, result.stderr)

    @unittest.skipUnless(COMPILER, "GCC or Clang is not installed")
    def test_native_boundary_values(self):
        result = self.native('show -9223372036854775808 % -1\nshow -9223372036854775808 * 1\nshow 9223372036854775807 * 1')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["0","-9223372036854775808","9223372036854775807"])

    def test_native_does_not_overwrite_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "main.artin"
            source.write_text("show 1")
            self.assertEqual(main(["native",str(source),"-o",str(source)]),1)
            self.assertEqual(source.read_text(),"show 1")


class TaskTests(unittest.TestCase):
    def check(self, source, expected):
        for engine in ("tree","vm"):
            with self.subTest(engine=engine):
                output = []
                run(source, output.append, engine=engine)
                self.assertEqual(output, expected)

    def batch(self, sources, extra=""):
        return 'import "std:task" as task\nr = task.parallel(' + json.dumps(sources) + ', 2, 1000)\n' + extra

    def test_order_and_isolation(self):
        self.check(self.batch(["x = 5\nshow x","show 3","show x"], 'show r[0]["output"][0]\nshow r[1]["output"][0]\nshow r[2]["ok"]'),
                   ["5","3","false"])

    def test_failure_and_partial_output(self):
        self.check(self.batch(['show 1\nraise "bad"','show 2'], 'show r[0]["ok"]\nshow r[0]["output"][0]\nshow r[1]["ok"]'), ["false","1","true"])

    def test_worker_limit(self):
        self.check(self.batch(["while true\nend","show 2"], 'show r[0]["ok"]\nshow r[1]["output"][0]'), ["false","2"])

    def test_input_disabled(self):
        self.check(self.batch(["show input()"], 'show r[0]["ok"]'), ["false"])

    def test_nested_disabled(self):
        self.check(self.batch(['import "std:task" as t\nt.parallel([])'], 'show r[0]["ok"]'), ["false"])

    def test_empty(self):
        self.check(self.batch([], 'show length(r)'), ["0"])

    def test_syntax_error(self):
        self.check(self.batch(["show )"], 'show r[0]["ok"]'), ["false"])

    def test_invalid_arguments(self):
        for args in ('[1]', '[], 0', '[], 9', '[], 2, 0', '[], 2, true'):
            with self.subTest(args=args), self.assertRaises(ArtinError):
                run('import "std:task" as t\nt.parallel('+args+')')

    def test_budget(self):
        for engine in ("tree","vm"):
            with self.subTest(engine=engine), self.assertRaises(ExecutionLimitError):
                run('import "std:task" as t\nt.parallel(["show 1"], 1, 1000)', engine=engine, step_limit=100)

    def test_parallel_io_overlaps(self):
        barrier = threading.Barrier(2)
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                try:
                    barrier.wait(timeout=5)
                    self.send_response(200)
                except threading.BrokenBarrierError:
                    self.send_response(503)
                self.end_headers()
            def log_message(self, *args):
                pass
        with http.server.ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                job = 'import "std:http" as h\nshow h.get("http://127.0.0.1:'+str(server.server_port)+'/")["status"]'
                output = []
                run(self.batch([job,job],'show r[0]["output"][0]\nshow r[1]["output"][0]'), output.append, engine="vm")
                self.assertEqual(output,["200","200"])
            finally:
                server.shutdown()
                thread.join()

    def test_output_limit(self):
        self.check('import "std:task" as t\nr = t.parallel(' + json.dumps(["repeat 4500 times\nshow 1\nend"]) + ', 1, 50000)\nshow r[0]["ok"]\nshow length(r[0]["output"])', ["false","4096"])

    def test_runtime_stats(self):
        self.check('import "std:runtime" as r\ns = r.stats()\nshow s["steps_used"] > 0\nshow s["steps_remaining"] > 0\nshow length(s["gc_counts"])\nshow r.collect() >= 0',
                   ["true","true","3","true"])


if __name__ == "__main__":
    unittest.main()

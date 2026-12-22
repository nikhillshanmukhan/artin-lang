import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from artin import Parser, lex, Runtime, display, run
from artin_debugger import Debugger, DebugQuit
from artin_native import CEmitter, NativeError, build_native

COMPILER = next((name for name in ("cc","gcc","clang") if shutil.which(name)),None)


def tree(source):
    return Parser(lex(source)).block()


@unittest.skipUnless(COMPILER,"GCC or Clang is not installed")
class NativeExtendedTests(unittest.TestCase):
    def execute(self,source,steps=1000000):
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/("demo.exe" if os.name=="nt" else "demo")
            build_native(tree(source),target,compiler=COMPILER,max_steps=steps)
            return subprocess.run([str(target)],capture_output=True,text=True,encoding="utf-8",timeout=10)

    def equivalent(self,source):
        output=[]
        run(source,output.append,engine="vm")
        result=self.execute(source)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),output)

    def test_typed_recursive_function(self):
        self.equivalent('''fun fact(n: integer): integer
if n <= 1
return 1
end
return n * fact(n - 1)
end
show fact(8)
''')

    def test_function_order_and_shadowing(self):
        self.equivalent('''fun f(n: integer): integer
show n
return n
end
fun g(x: integer, y: integer): integer
let z: integer = x + y
return z
end
show g(f(2), f(3))
show f(4) + f(5)
''')

    def test_short_circuit_function(self):
        self.equivalent('''fun noisy(): boolean
show "called"
return true
end
show false and noisy()
show true or noisy()
show true and noisy()
''')

    def test_while_condition_recomputed(self):
        self.equivalent('''fun small(n: integer): boolean
return n < 3
end
x = 0
while small(x)
show x
x = x + 1
end
''')

    def test_text_and_unicode_index(self):
        self.equivalent('''fun greet(n: text): text
return "Hi, " + n
end
name = "தமிழ்😀"
show greet(name)
show length(name)
show name[-1]
show name[0]
show name == "தமிழ்😀"
show name != "AI"
''')

    def test_nul_and_utf8(self):
        self.equivalent('show length("a\\u0000é")\nshow "a\\u0000é"[1] == "\\u0000"\nshow "é" + "😀"')

    def test_list_alias_and_concat(self):
        self.equivalent('''let a: list = [1, 2, 3]
b = a
b[-1] = 8
show a
show b == [1, 2, 8]
show a + [9, 10]
show length(a)
''')

    def test_list_text_escaping(self):
        self.equivalent('''a = ["hi", "quote\\\"", "newline\\n", "tab\\t", "null\\u0000", "😀"]
show a
show a[4] == "null\\u0000"
show a == ["hi", "quote\\\"", "newline\\n", "tab\\t", "null\\u0000", "😀"]
''')

    def test_list_boolean(self):
        self.equivalent('a = [true, false]\na[1] = true\nshow a\nshow a == [true,true]')

    def test_for_snapshot(self):
        self.equivalent('''a = [1, 2, 3]
for n in a
    show n
    a[1] = 99
end
show a
''')

    def test_constant_list_mutable(self):
        self.equivalent('const data = [1,2]\ndata[0] = 9\nshow data')

    def test_out_of_range(self):
        for source in ('show "x"[2]','show [1,2][-3]','a=[1,2]\na[3]=5'):
            with self.subTest(source=source):
                result=self.execute(source)
                self.assertEqual(result.returncode,1)
                self.assertIn("index out of range",result.stderr)

    def test_missing_return(self):
        result=self.execute('fun f(): integer\nshow 1\nend\nshow f()')
        self.assertEqual(result.returncode,1)
        self.assertIn("without return",result.stderr)

    def test_recursion_limit(self):
        result=self.execute('fun f(): integer\nreturn f()\nend\nshow f()')
        self.assertEqual(result.returncode,1)
        self.assertIn("recursion depth",result.stderr)

    def test_heap_limit(self):
        result=self.execute('s = "x"\nrepeat 28 times\ns = s + s\nend')
        self.assertEqual(result.returncode,1)
        self.assertIn("heap limit",result.stderr)


class NativeRejectionTests(unittest.TestCase):
    def test_unsupported_or_type_mismatch(self):
        for source in ('show []','show [1,"x"]','show [[1],[2]]','a=[1,2]\na[0]=false',
                       'fun f(n): integer\nreturn n\nend','fun f(): integer\nreturn true\nend',
                       'fun f(n: integer): integer\nreturn n\nend\nshow f("x")',
                       'fun f(n: integer): integer\nreturn n\nend\nshow f()',
                       'x=1\nfun f(): integer\nreturn x\nend',
                       'show f()\nfun f(): integer\nreturn 1\nend',
                       'fun f(): list\nreturn [1]\nend','show {"a":1,"b":true}',
                       'if true\nfun f(): integer\nreturn 1\nend\nend'):
            with self.subTest(source=source),self.assertRaises(NativeError):
                CEmitter().generate(tree(source),1000)


class DebuggerTests(unittest.TestCase):
    def session(self,source,commands,breakpoints=()):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"test.artin"
            path.write_text(source,encoding="utf-8")
            output=[]
            runtime=Runtime(source=path,output=output.append)
            sequence=iter(commands)
            runtime.debugger=Debugger(path,display=display,output=output.append,
                                      input_fn=lambda prompt:next(sequence),breakpoints=breakpoints)
            runtime.block(tree(source),runtime.global_scope)
            return output

    def test_step_and_variable(self):
        out=self.session("x = 4\nx = x + 2\nshow x",["s","p x","s","p x","c"])
        self.assertIn("4",out); self.assertIn("6",out)
        self.assertEqual(sum(line.startswith("Paused") for line in out),3)

    def test_break_continue(self):
        out=self.session("x = 1\nx = 2\nshow x",["b 3","c","p x","c"])
        self.assertEqual(sum(line.startswith("Paused") for line in out),2)
        self.assertIn("2",out)

    def test_breakpoints_preconfigured(self):
        out=self.session("x = 1\nx = 2\nshow x",["c","locals","delete 3","c"],[3])
        self.assertIn("x = 2",out)
        self.assertTrue(any(line.startswith("Removed breakpoint") for line in out))

    def test_breakpoint_normalizes_source_path(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "sub").mkdir()
            path = folder / "test.artin"
            path.write_text("x = 1\nshow x", encoding="utf-8")
            output = []
            commands = iter(["c", "p x", "c"])
            runtime = Runtime(source=folder / "sub" / ".." / "test.artin", output=output.append)
            runtime.debugger = Debugger(path, display=display, output=output.append,
                                        input_fn=lambda prompt: next(commands), breakpoints=[2])
            runtime.block(tree(path.read_text()), runtime.global_scope)
            self.assertEqual(sum(v.startswith("Paused") for v in output), 2)
            self.assertEqual(output.count("1"), 2)

    def test_function_local(self):
        out=self.session("fun f(x: integer): integer\nreturn x+1\nend\nshow f(4)",["c","p x","c"],[2])
        self.assertIn("4",out);self.assertIn("5",out)

    def test_no_evaluation_and_invalid(self):
        out=self.session("x=1\nshow x",["p x+1","break nope","nonsense","c"])
        self.assertIn("Unknown variable 'x+1'",out)
        self.assertTrue(any("Unknown command" in line for line in out))

    def test_quit_not_catchable(self):
        with self.assertRaises(DebugQuit):
            self.session('try\nshow 1\ncatch e\nshow e\nend',["s","q"])

    def test_source_list(self):
        out=self.session("show 1\nshow 2",["list","where","c"])
        self.assertTrue(any("1 show 1" in line for line in out))
        self.assertTrue(any(line.endswith(":1") for line in out))


if __name__=="__main__":
    unittest.main()

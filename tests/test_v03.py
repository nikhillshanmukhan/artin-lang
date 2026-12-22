import functools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_artin
import test_v02
from artin import run, compile_source, run_bytecode, load_bytecode, bytecode_document, ArtinError, ExecutionLimitError, init_project, install_package, list_packages


# Repeat every previous test against the new VM, including errors and modules.
class VMOriginalTests(test_artin.ArtinTests):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(test_artin, "run", functools.partial(run, engine="vm")).start()


class VMV02Tests(test_v02.ArtinV02Tests):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(test_v02, "run", functools.partial(run, engine="vm")).start()


class NewLanguageTests(unittest.TestCase):
    def check(self, code, expected):
        for engine in ("tree", "vm"):
            with self.subTest(engine=engine):
                output = []
                run(code, output.append, engine=engine)
                self.assertEqual(output, expected)

    def test_elif(self):
        self.check('if false\nshow 1\nelif true\nshow 2\nelif true\nshow 3\nelse\nshow 4\nend', ['2'])

    def test_continue_break(self):
        self.check('for n in range(5)\nif n == 1\ncontinue\nend\nif n == 3\nbreak\nend\nshow n\nend', ['0','2'])

    def test_nested_break(self):
        self.check('repeat 2 times\nrepeat 3 times\nshow "inner"\nbreak\nend\nshow "outer"\nend', ['inner','outer','inner','outer'])

    def test_while_continue(self):
        self.check('n = 0\nwhile n < 5\nn = n + 1\nif n == 2\ncontinue\nend\nif n == 4\nbreak\nend\nshow n\nend', ['1','3'])

    def test_bare_return(self):
        self.check('fun f()\nreturn\nshow "unreachable"\nend\nshow f()', ['null'])

    def test_catch(self):
        self.check('try\nshow 1 / 0\ncatch err\nshow contains(err, "division by zero")\nend\nshow "alive"', ['true','alive'])

    def test_try_success(self):
        self.check('try\nshow "ok"\ncatch e\nshow "unexpected"\nend', ['ok'])

    def test_custom_error(self):
        self.check('try\nraise "custom error"\ncatch err\nshow contains(err, "custom error")\nend', ['true'])

    def test_assert(self):
        self.check('assert true, "ignored"\ntry\nassert 2 == 3, "numbers differ"\ncatch err\nshow contains(err, "numbers differ")\nend', ['true'])

    def test_return_through_try(self):
        self.check('fun f()\ntry\nreturn 7\ncatch err\nreturn 8\nend\nend\nshow f()', ['7'])

    def test_break_outside_loop(self):
        for engine in ("tree","vm"):
            with self.assertRaisesRegex(ArtinError,"break outside a loop"):
                run('break', engine=engine)

    def test_break_inside_nested_function_invalid(self):
        for engine in ("tree","vm"):
            with self.assertRaisesRegex(ArtinError,"break outside a loop"):
                run('repeat 1 times\nfun f()\nbreak\nend\nend', engine=engine)

    def test_fatal_limit_uncatchable(self):
        for engine in ("tree","vm"):
            with self.assertRaises(ExecutionLimitError):
                run('try\nwhile true\nend\ncatch err\nshow "caught"\nend', step_limit=15, engine=engine)

    def test_math_stats(self):
        self.check('import "std:math" as m\nimport "std:stats" as s\nshow m.floor(m.pi)\nshow s.mean([1, 2, 3])\nshow s.sum([2, 4])', ['3','2','6'])

    def test_json_and_types(self):
        self.check('import "std:json" as j\nvalue = j.parse("{\\"a\\": 1}")\nshow type(value)\nshow value["a"]\nshow j.stringify([true, null])', ['dictionary','1','[true, null]'])

    def test_bad_json(self):
        self.check('import "std:json" as j\ntry\nshow j.parse("1e999")\ncatch err\nshow contains(err, "nonfinite")\nend', ['true'])

    def test_list_utilities(self):
        self.check('values = [3, 1, 2]\nshow sort(values)\nshow pop(values)\nshow contains(values, 3)\nshow contains([true], 1)', ['[1, 2, 3]','2','true','false'])

    def test_unknown_standard_module(self):
        for engine in ("tree","vm"):
            with self.assertRaisesRegex(ArtinError, "unknown standard module"):
                run('import "std:unknown" as u', engine=engine)

    def test_bytecode_roundtrip(self):
        source = 'fun twice(x)\nreturn x * 2\nend\nshow twice(21)'
        code = load_bytecode(json.dumps(bytecode_document(compile_source(source))))
        values = []
        run_bytecode(code, values.append)
        self.assertEqual(values,['42'])

    def test_bytecode_malformed_opcode(self):
        with self.assertRaisesRegex(ArtinError,"invalid bytecode opcode"):
            load_bytecode('{"format":"ARTIN bytecode","version":1,"instructions":[["BAD",1]]}')

    def test_bytecode_stack_underflow(self):
        with self.assertRaisesRegex(ArtinError,"stack underflow"):
            load_bytecode('{"format":"ARTIN bytecode","version":1,"instructions":[["SHOW",1]]}')

    def test_bytecode_return_outside_function(self):
        with self.assertRaisesRegex(ArtinError,"return outside"):
            load_bytecode('{"format":"ARTIN bytecode","version":1,"instructions":[["CONST",1,1],["RETURN",1]]}')

    def test_bytecode_version(self):
        with self.assertRaisesRegex(ArtinError,"unsupported"):
            load_bytecode('{"format":"ARTIN bytecode","version":99,"instructions":[]}')

    def test_cli_compile_exec_check(self):
        script=Path(__file__).resolve().parents[1]/"artin.py"
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/"example.artin"
            file.write_text("show 6 * 7\n",encoding="utf-8")
            def cli(*args):
                return subprocess.run([sys.executable,str(script),*map(str,args)],capture_output=True,text=True,check=True)
            self.assertIn("OK:",cli("check",file).stdout)
            cli("compile",file)
            self.assertEqual(cli("exec",file.with_suffix(".artc")).stdout.strip(),"42")
            self.assertEqual(cli("run",file,"--engine","tree").stdout.strip(),"42")


    def test_trace(self):
        trace, output = [], []
        run("show 7",output.append,engine="vm",trace=trace.append)
        self.assertEqual(output,["7"])
        self.assertTrue(any("SHOW" in instruction for instruction in trace))

    def test_project_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            app=init_project(root/"app")
            package=init_project(root/"toolbox")
            (package/"main.artin").write_text("fun double(x)\nreturn x * 2\nend",encoding="utf-8")
            install_package(app,package)
            self.assertEqual(list_packages(app)[0]["name"],"toolbox")
            for engine in ("tree","vm"):
                output=[]
                run('import "pkg:toolbox" as tool\nshow tool.double(21)',output.append,source_path=app/"main.artin",engine=engine)
                self.assertEqual(output,["42"])
            with self.assertRaisesRegex(ArtinError,"already installed"):
                install_package(app,package)

    def test_package_entry_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            app=init_project(root/"app")
            package=init_project(root/"toolbox")
            (package/"artin.json").write_text('{"name":"toolbox","version":"0.1.0","entry":"../app/main.artin"}')
            with self.assertRaisesRegex(ArtinError,"remain inside"):
                install_package(app,package)

    def test_init_preserves_existing_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"app"
            init_project(root)
            original=(root/"main.artin").read_text()
            with self.assertRaisesRegex(ArtinError,"does not overwrite"):
                init_project(root)
            self.assertEqual((root/"main.artin").read_text(),original)


if __name__=="__main__":
    unittest.main()

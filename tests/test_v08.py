import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from artin import ArtinError, Parser, lex, compile_source, KEYWORDS, init_project, install_package, write_package_lock, verify_package_lock, run
from artin_lsp import serve, read_message, write_message
from artin_native import CEmitter, NativeError
import test_v07


class Native08Tests(unittest.TestCase):
    def equivalent(self,source):
        # Reuse native execution harness without inheriting old test cases.
        runner=test_v07.NativeExtendedTests()
        from test_v07 import COMPILER
        if not COMPILER: self.skipTest("C compiler unavailable")
        runner.equivalent(source)

    def test_native_classes(self):
        self.equivalent(Path("examples/native_objects.artin").read_text(encoding="utf-8"))

    def test_instances_and_aliasing(self):
        self.equivalent('''class Box
    let n: integer = 1
    fun set(x: integer): null
        self.n = x
    end
    fun get(): integer
        return self.n
    end
end
a = Box()
b = Box()
c = a
c.set(7)
show a.get()
show b.get()
show a == c
show a == b
show a
''')

    def test_method_calls(self):
        self.equivalent('''class Sample
    let _name: text = "ARTIN"
    fun label(): text
        return self._hidden()
    end
    fun _hidden(): text
        return self._name
    end
end
show Sample().label()
''')

    def test_dict_values_and_keys(self):
        self.equivalent('''d = {"a": "one", "b": "two"}
alias = d
alias["c"] = "three"
d["a"] = "first"
show d["a"]
show length(d)
show keys(d)
show d == {"c": "three", "b": "two", "a": "first"}
show d
for k in d
    show k
end
''')

    def test_dictionary_duplicate_keys(self):
        self.equivalent('show {"a":1, "a":2}')

    def test_dynamic_list_resize(self):
        self.equivalent('''a = [1]
b = a
repeat 20 times
    append(b, 3)
end
show length(a)
show pop(a)
show length(b)
show append(a, 4)
show a[-1]
''')

    def test_list_pop_to_empty_and_regrow(self):
        self.equivalent('a = ["a"]\nshow pop(a)\nshow a\nappend(a,"b")\nshow a')

    def test_class_rejects_unsupported(self):
        for source in ('class A\nlet n: integer=1\nend\nclass B extends A\nlet n: integer=2\nend',
                       'class A\nlet _n: integer=1\nend\nshow A()._n',
                       'class A\nconst n: integer=1\nend\na=A()\na.n=2',
                       'class A\nfun init(): integer\nreturn 1\nend\nend',
                       'class A\nlet n: integer=1\nend\nshow A(1)',
                       'd={"a":1}\nd["b"]=false','a=[1]\nappend(a,"x")'):
            with self.subTest(source=source),self.assertRaises(NativeError):
                CEmitter().generate(Parser(lex(source)).block(),10000)


class LSPTests(unittest.TestCase):
    def session(self,messages):
        source=io.BytesIO(); output=io.BytesIO()
        for message in messages: write_message(source,{"jsonrpc":"2.0",**message})
        source.seek(0)
        code=serve(source,output,compile_source,lex,KEYWORDS)
        self.assertEqual(code,0)
        output.seek(0); result=[]
        while (message:=read_message(output)) is not None: result.append(message)
        return result

    def test_full_protocol(self):
        uri="file:///sample.artin"
        result=self.session([
            {"id":1,"method":"initialize","params":{}},
            {"method":"textDocument/didOpen","params":{"textDocument":{"uri":uri,"version":1,"text":"let x = )"}}},
            {"method":"textDocument/didChange","params":{"textDocument":{"uri":uri,"version":2},"contentChanges":[{"text":"let score = 5\nshow score"}]}},
            {"id":2,"method":"textDocument/completion","params":{"textDocument":{"uri":uri},"position":{"line":1,"character":2}}},
            {"method":"textDocument/didClose","params":{"textDocument":{"uri":uri}}},
            {"id":3,"method":"shutdown"},{"method":"exit"}])
        self.assertEqual(result[0]["result"]["capabilities"]["textDocumentSync"]["change"],1)
        self.assertEqual(len(result[1]["params"]["diagnostics"]),1)
        self.assertEqual(result[2]["params"]["diagnostics"],[])
        labels={item["label"] for item in result[3]["result"]["items"]}
        self.assertTrue({"score","show","length"}.issubset(labels))
        self.assertEqual(result[4]["params"]["diagnostics"],[])

    def test_type_diagnostic(self):
        result=self.session([{"method":"textDocument/didOpen","params":{"textDocument":{"uri":"file:///x.artin","version":1,"text":"let n: integer = \"bad\""}}}])
        self.assertTrue(result[0]["params"]["diagnostics"])

    def test_utf16_diagnostic(self):
        result=self.session([{"method":"textDocument/didOpen","params":{"textDocument":{"uri":"file:///x.artin","version":1,"text":"show \"😀\" @"}}}])
        self.assertEqual(result[0]["params"]["diagnostics"][0]["range"]["start"]["character"],10)

    def test_cli_stdio(self):
        data=io.BytesIO()
        for msg in [{"id":1,"method":"initialize"},{"id":2,"method":"shutdown"},{"method":"exit"}]:
            write_message(data,{"jsonrpc":"2.0",**msg})
        r=subprocess.run([sys.executable,"artin.py","lsp"],input=data.getvalue(),capture_output=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(read_message(io.BytesIO(r.stdout))["result"]["serverInfo"]["version"],"1.0.0")

    def test_bad_framing(self):
        self.assertEqual(serve(io.BytesIO(b"Content-Length: 999999999\r\n\r\n"),io.BytesIO(),compile_source,lex,KEYWORDS),1)


class PackageLockTests(unittest.TestCase):
    def test_lock_and_verify_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            project=init_project(root/"app","app")
            package=init_project(root/"pkg","pkg")
            install_package(project,package)
            lock=write_package_lock(project)
            self.assertEqual(verify_package_lock(project),1)
            first=lock.read_bytes()
            write_package_lock(project)
            self.assertEqual(first,lock.read_bytes())
            (project/"artin_packages"/"pkg"/"main.artin").write_text("show 99",encoding="utf-8")
            with self.assertRaisesRegex(ArtinError,"mismatch"): verify_package_lock(project)

    def test_added_source_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            project=init_project(root/"app","app")
            package=init_project(root/"pkg","pkg")
            install_package(project,package)
            write_package_lock(project)
            (project/"artin_packages"/"pkg"/"extra.artin").write_text("show 1")
            with self.assertRaisesRegex(ArtinError,"mismatch"): verify_package_lock(project)

    def test_empty_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root=init_project(Path(directory)/"app","app")
            write_package_lock(root)
            self.assertEqual(verify_package_lock(root),0)


if __name__=="__main__":
    unittest.main()

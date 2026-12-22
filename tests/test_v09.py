import io
from pathlib import Path
import subprocess
import tempfile
import unittest

from artin import (ArtinError, Parser, lex, compile_source, KEYWORDS, init_project, run,
                   publish_registry, list_registry, fetch_registry, write_package_lock, verify_package_lock)
from artin_native import CEmitter, NativeError, build_native
from artin_lsp import serve, write_message, read_message
import test_v07


class Native09Tests(unittest.TestCase):
    def equivalent(self,source):
        if not test_v07.COMPILER: self.skipTest("C compiler unavailable")
        test_v07.NativeExtendedTests().equivalent(source)

    def execute(self,source,steps=1000000,heap=64):
        if not test_v07.COMPILER: self.skipTest("C compiler unavailable")
        with tempfile.TemporaryDirectory() as folder:
            from os import name
            target=Path(folder)/("test.exe" if name=="nt" else "test")
            build_native(Parser(lex(source)).block(),target,compiler=test_v07.COMPILER,
                         max_steps=steps,heap_mib=heap)
            return subprocess.run([str(target)],capture_output=True,text=True,encoding="utf-8",timeout=10)

    def test_inheritance_example(self):
        self.equivalent(Path("examples/native_inheritance.artin").read_text(encoding="utf-8"))

    def test_super_and_private_fields(self):
        self.equivalent('''class Base
    let _n: integer = 1
    fun init(n: integer)
        self._n = n
    end
    fun value(): integer
        return self._n
    end
end
class Derived extends Base
    let extra: integer = 2
    fun init(n: integer)
        super.init(n)
    end
    fun value(): integer
        return super.value() + self.extra
    end
end
d = Derived(5)
show d.value()
let b: Base = d
show b.value()
show b == d
show b
''')

    def test_inherited_constructor(self):
        self.equivalent('''class Base
    let n: integer = 0
    fun init(x: integer)
        self.n = x
    end
end
class Child extends Base
end
class Grandchild extends Child
end
show Grandchild(42).n
''')

    def test_base_typed_parameter_and_return(self):
        self.equivalent('''class Base
    fun value(): integer
        return 1
    end
end
class Child extends Base
    fun value(): integer
        return 2
    end
end
fun get(): Base
    return Child()
end
fun calc(x: Base): integer
    return x.value()
end
show calc(get())
''')

    def test_invalid_inheritance(self):
        for source in ('''class B extends Missing
end''','''class A
    fun value(): integer
        return 1
    end
end
class B extends A
    fun value(): text
        return "bad"
    end
end''','''class A
    let _x: integer = 1
end
class B extends A
    fun bad(): integer
        return self._x
    end
end'''):
            with self.subTest(source=source),self.assertRaises(NativeError):
                CEmitter().generate(Parser(lex(source)).block(),10000)

    def test_decimal_arithmetic(self):
        self.equivalent('''let x: decimal = 2.5
show x + 1
show 2 * x
show 9 / 2
show -7.5 % 2.0
show 7.5 % -2.0
show 1.0
show 10.0
show -0.0
show 0.00001
show 1000000000000000.0
show x < 3
show 9007199254740993 == 9007199254740992.0
show 9007199254740993 > 9007199254740992.0
show -9223372036854775808 == -9223372036854775808.0
''')

    def test_decimal_collections(self):
        self.equivalent('a=[1.5,2.0]\nappend(a,3.25)\nshow a\nshow a == [1.5,2.0,3.25]\nd={"x":1.5}\nd["y"]=2.25\nshow d\nshow d=={"y":2.25,"x":1.5}')

    def test_division_by_zero(self):
        result=self.execute("show 1.0 / 0.0")
        self.assertEqual(result.returncode,1)
        self.assertIn("division by zero",result.stderr)

    def test_decimal_overflow(self):
        source="x=1.0\nrepeat 400 times\nx=x*10.0\nend\nshow x"
        result=self.execute(source)
        self.assertEqual(result.returncode,1)
        self.assertIn("non-finite decimal",result.stderr)

    def test_snapshot_memory_reclaimed(self):
        result=self.execute("a=[1,2,3]\nrepeat 20000 times\nfor n in a\nend\nend\nshow length(a)",steps=200000,heap=1)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),"3")

    def test_configured_heap_limit(self):
        result=self.execute('s="x"\nrepeat 30 times\ns=s+s\nend',heap=1)
        self.assertEqual(result.returncode,1)
        self.assertIn("heap limit",result.stderr)
        for value in (0,1025):
            with self.assertRaises(NativeError):
                CEmitter().generate(Parser(lex("show 1")).block(),100,value)


class RegistryTests(unittest.TestCase):
    def test_publish_fetch_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            package=init_project(root/"pkg","example")
            project=init_project(root/"app","app")
            registry=root/"registry"
            manifest=publish_registry(registry,package)
            self.assertEqual(manifest["name"],"example")
            self.assertEqual(list_registry(registry),[manifest])
            fetch_registry(project,registry,"example","0.1.0")
            write_package_lock(project)
            self.assertEqual(verify_package_lock(project),1)
            with self.assertRaisesRegex(ArtinError,"already exists"): publish_registry(registry,package)
            with self.assertRaisesRegex(ArtinError,"already installed"): fetch_registry(project,registry,"example","0.1.0")

    def test_registry_tamper(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            package=init_project(root/"pkg","example")
            project=init_project(root/"app","app")
            registry=root/"registry"
            publish_registry(registry,package)
            (registry/"example"/"0.1.0"/"main.artin").write_text("show 99",encoding="utf-8")
            with self.assertRaisesRegex(ArtinError,"integrity mismatch"):
                fetch_registry(project,registry,"example","0.1.0")
            self.assertFalse((project/"artin_packages").exists())

    def test_registry_path_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            project=init_project(root/"app","app")
            for name,version in (("../wrong","0.1.0"),("name","../oops")):
                with self.assertRaises(ArtinError): fetch_registry(project,root/"registry",name,version)


class Editor09Tests(unittest.TestCase):
    def session(self,text,requests):
        uri="file:///code.artin"
        source=io.BytesIO();output=io.BytesIO()
        messages=[{"id":1,"method":"initialize"},{"method":"textDocument/didOpen","params":{"textDocument":{"uri":uri,"text":text,"version":1}}}]
        messages.extend({"id":i+2,"method":method,"params":{"textDocument":{"uri":uri},**params}} for i,(method,params) in enumerate(requests))
        messages.extend([{"id":100,"method":"shutdown"},{"method":"exit"}])
        for msg in messages: write_message(source,{"jsonrpc":"2.0",**msg})
        source.seek(0)
        self.assertEqual(serve(source,output,compile_source,lex,KEYWORDS),0)
        output.seek(0); replies={}
        while (response:=read_message(output)) is not None:
            if "id" in response: replies[response["id"]]=response["result"]
        return replies

    def test_definition_hover_outline(self):
        replies=self.session("fun f(): integer\nreturn 1\nend\nshow f()",[
            ("textDocument/definition",{"position":{"line":3,"character":5}}),
            ("textDocument/hover",{"position":{"line":3,"character":5}}),
            ("textDocument/documentSymbol",{}),
            ("textDocument/completion",{"position":{"line":3,"character":5}})])
        self.assertEqual(replies[2]["range"]["start"]["line"],0)
        self.assertIn("function: f",replies[3]["contents"]["value"])
        self.assertEqual(replies[4][0]["name"],"f")
        self.assertEqual(next(v["kind"] for v in replies[5]["items"] if v["label"]=="f"),3)

    def test_ambiguous_definition(self):
        replies=self.session("let x=1\nif true\nlet x=2\nshow x\nend",[
            ("textDocument/definition",{"position":{"line":3,"character":5}})])
        self.assertIsNone(replies[2])

    def test_keyword_hover(self):
        replies=self.session("show 1",[("textDocument/hover",{"position":{"line":0,"character":1}})])
        self.assertIn("keyword",replies[2]["contents"]["value"])


if __name__=="__main__":
    unittest.main()

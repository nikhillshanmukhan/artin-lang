import json
import weakref
import gc
import unittest
from artin import (
    ArtinError, Runtime, Parser, lex, run, compile_source,
    load_bytecode, bytecode_document, run_bytecode
)


class ObjectAndTypeTests(unittest.TestCase):
    def check(self, source, expected):
        for engine in ("tree","vm"):
            with self.subTest(engine=engine):
                output=[]
                run(source,output.append,engine=engine)
                self.assertEqual(output,expected)

    def rejects(self, source, message):
        for engine in ("tree","vm"):
            with self.subTest(engine=engine):
                with self.assertRaisesRegex(ArtinError,message):
                    run(source,engine=engine)

    def test_constructor_and_methods(self):
        self.check('class Person\nfun init(name)\nself.name = name\nend\nfun greet()\nreturn "Hello " + self.name\nend\nend\np = Person("Ada")\nshow p.greet()',["Hello Ada"])

    def test_fields_and_instance_isolation(self):
        self.check('class Box\nlet items: list = []\nlet n: integer = 1\nend\na = Box()\nb = Box()\nappend(a.items, 5)\na.n = 3\nshow b.items\nshow b.n\nshow a.items',["[]","1","[5]"])

    def test_inheritance_super(self):
        self.check('class Parent\nfun init(name)\nself.name = name\nend\nfun speak()\nreturn self.name\nend\nend\nclass Child extends Parent\nfun init(name)\nsuper.init(name)\nend\nfun speak()\nreturn super.speak() + "!"\nend\nend\nc = Child("Ada")\nshow c.speak()\nshow is_instance(c, Parent)\nshow type(c)',["Ada!","true","Child"])

    def test_inherited_constructor(self):
        self.check('class A\nfun init(n)\nself.n = n\nend\nend\nclass B extends A\nend\nshow B(7).n',["7"])

    def test_private_field_access(self):
        self.check('class Box\nlet _value = 2\nfun get()\nreturn self._value\nend\nend\nb = Box()\nshow b.get()',["2"])
        self.rejects('class Box\nlet _value = 2\nend\nshow Box()._value',"private member")

    def test_private_field_assignment(self):
        self.rejects('class Box\nlet _value = 2\nend\nb = Box()\nb._value = 9',"private member")

    def test_private_method(self):
        self.check('class Box\nfun _hidden()\nreturn 42\nend\nfun get()\nreturn self._hidden()\nend\nend\nshow Box().get()',["42"])
        self.rejects('class Box\nfun _hidden()\nreturn 42\nend\nend\nshow Box()._hidden()',"private member")

    def test_subclass_private_access(self):
        self.rejects('class A\nlet _v = 4\nend\nclass B extends A\nfun get()\nreturn self._v\nend\nend\nshow B().get()',"private member")

    def test_private_base_method_self(self):
        self.check('class A\nfun _secret()\nreturn 1\nend\nfun get()\nreturn self._secret()\nend\nend\nclass B extends A\nfun _secret()\nreturn 2\nend\nend\nshow B().get()',["1"])

    def test_constants(self):
        self.rejects('const x: integer = 2\nx = 3',"constant")
        self.rejects('class A\nconst n: integer = 1\nend\na = A()\na.n = 2',"constant field")
        self.check('const items: list = []\nappend(items, 1)\nshow items',["[1]"])

    def test_typed_binding(self):
        self.check('let n: number = 7\nn = 2.5\nshow n',["2.5"])
        self.rejects('let x: integer = "bad"',"expects integer")
        self.rejects('let x: text = "ok"\nx = 2',"expects text")

    def test_typed_field(self):
        self.rejects('class A\nlet n: integer = 1\nend\na = A()\na.n = "bad"',"expects integer")

    def test_typed_class(self):
        self.check('class Base\nend\nclass Child extends Base\nend\nlet x: Base = Child()\nshow is_instance(x, Base)',["true"])
        self.rejects('class Base\nend\nlet x: Base = 2',"expects Base")

    def test_typed_parameters_assignment(self):
        self.rejects('fun f(x: integer)\nx = "bad"\nend\nf(1)',"expects integer")
        self.rejects('fun f(x: integer)\nreturn x\nend\nshow f("bad")',"no matching overload")

    def test_return_type(self):
        self.rejects('fun f(): text\nreturn 4\nend\nshow f()',"expects text")
        self.check('fun f(): integer\nreturn 4\nend\nshow f()',["4"])

    def test_identity(self):
        self.check('class A\nend\na = A()\nb = a\nshow a == b\nshow a == A()',["true","false"])

    def test_class_names_do_not_spoof_primitive_types(self):
        self.rejects('class integer\nend\nlet n: integer = integer()',"expects integer")

    def test_overloading_arity_and_types(self):
        self.check('fun f(x)\nreturn "any"\nend\nfun f(x: integer)\nreturn "integer"\nend\nfun f(x: number)\nreturn "number"\nend\nfun f(x,y)\nreturn "two"\nend\nshow f(1)\nshow f(1.5)\nshow f("x")\nshow f(1,2)',["integer","number","any","two"])

    def test_overload_subclass_specificity(self):
        self.check('class A\nend\nclass B extends A\nend\nfun f(x: A)\nreturn "base"\nend\nfun f(x: B)\nreturn "child"\nend\nshow f(B())',["child"])

    def test_ambiguous_overload(self):
        self.rejects('fun f(a: integer,b)\nend\nfun f(a,b: integer)\nend\nf(1,1)',"ambiguous overload")

    def test_duplicate_overload(self):
        self.rejects('fun f(a)\nend\nfun f(b: any)\nend',"duplicate overload")

    def test_method_overload_override(self):
        self.check('class A\nfun say()\nreturn "base"\nend\nfun say(n: integer)\nreturn n\nend\nend\nclass B extends A\nfun say()\nreturn "derived"\nend\nend\nb = B()\nshow b.say()\nshow b.say(7)',["derived","7"])

    def test_constructor_overload(self):
        self.check('class A\nfun init()\nself.n = 1\nend\nfun init(n: integer)\nself.n = n\nend\nend\nshow A().n\nshow A(5).n',["1","5"])

    def test_constructor_non_null(self):
        self.rejects('class A\nfun init()\nreturn 1\nend\nend\na = A()',"constructor must return null")

    def test_no_external_field_creation(self):
        self.rejects('class A\nend\na = A()\na.x = 2',"outside a method")

    def test_super_without_base(self):
        self.rejects('class A\nfun f()\nreturn super.f()\nend\nend\nshow A().f()',"no base class")

    def test_conflicting_member(self):
        self.rejects('class A\nlet x = 1\nfun x()\nend\nend',"conflicts")

    def test_bytecode_roundtrip(self):
        source='class A\nlet n: integer = 4\nfun get(): integer\nreturn self.n\nend\nend\nshow A().get()'
        output=[]
        run_bytecode(load_bytecode(json.dumps(bytecode_document(compile_source(source)))),output.append)
        self.assertEqual(output,["4"])

    def test_v1_bytecode_compatibility(self):
        old={"format":"ARTIN bytecode","version":1,"instructions":[["CONST",1,9],["SHOW",1]]}
        output=[]
        run_bytecode(load_bytecode(json.dumps(old)),output.append)
        self.assertEqual(output,["9"])

    def test_bad_bytecode_methods(self):
        doc={"format":"ARTIN bytecode","version":2,"instructions":[["CONST",1,None],["CLASS",1,"A",[],[["f",[],None,None,[]]]]]}
        with self.assertRaisesRegex(ArtinError,"annotations"):
            load_bytecode(json.dumps(doc))

    def test_optional_static_checker(self):
        with self.assertRaisesRegex(ArtinError,"static type check"):
            compile_source('let x: text = 7',check_types=True)
        with self.assertRaisesRegex(ArtinError,"static type check"):
            compile_source('fun f(): integer\nreturn "bad"\nend',check_types=True)
        compile_source('let x: integer = 7\nshow x',check_types=True)

    def test_object_cycles_reclaimed_by_host_gc(self):
        runtime=Runtime()
        runtime.block(Parser(lex('class A\nfun init()\nself.link = self\nend\nend\na = A()')).block(),runtime.global_scope)
        obj=runtime.global_scope.get("a")
        ref=weakref.ref(obj)
        del obj
        runtime.global_scope.assign("a",None)
        gc.collect()
        self.assertIsNone(ref())


if __name__=="__main__":
    unittest.main()

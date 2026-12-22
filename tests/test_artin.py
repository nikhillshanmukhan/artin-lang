import unittest
from artin import run, ArtinError


class ArtinTests(unittest.TestCase):
    def output(self, source):
        result = []
        run(source, result.append)
        return result

    def test_hello(self):
        self.assertEqual(self.output('name = "World"\nshow "Hello, " + name'), ["Hello, World"])

    def test_math_precedence(self):
        self.assertEqual(self.output("show 2 + 3 * 4\nshow (2 + 3) * 4\nshow -5 % 3"), ["14", "20", "1"])

    def test_logic(self):
        self.assertEqual(self.output("show not 1 == 2\nshow false and missing\nshow true or missing\nshow true == 1"), ["true", "false", "true", "false"])

    def test_condition(self):
        self.assertEqual(self.output('if 2 > 1\nshow "yes"\nelse\nshow "no"\nend'), ["yes"])

    def test_else(self):
        self.assertEqual(self.output('if false\nshow "yes"\nelse\nshow "no"\nend'), ["no"])

    def test_loops(self):
        self.assertEqual(self.output("let x = 0\nrepeat 3 times\nx = x + 2\nend\nwhile x > 4\nx = x - 1\nend\nshow x"), ["4"])

    def test_function(self):
        self.assertEqual(self.output("fun add(a, b)\nreturn a + b\nend\nshow add(2, 3)"), ["5"])

    def test_recursion(self):
        self.assertEqual(self.output("fun fact(n)\nif n <= 1\nreturn 1\nend\nreturn n * fact(n - 1)\nend\nshow fact(5)"), ["120"])

    def test_scope(self):
        self.assertEqual(self.output("let x = 1\nif true\nlet x = 2\nshow x\nend\nshow x"), ["2", "1"])

    def test_closure(self):
        self.assertEqual(self.output("fun outer(a)\nfun inner(b)\nreturn a + b\nend\nreturn inner\nend\nf = outer(4)\nshow f(3)"), ["7"])

    def test_null(self):
        self.assertEqual(self.output("fun noop()\nend\nshow noop()\nshow null"), ["null", "null"])

    def test_builtins(self):
        self.assertEqual(self.output('show length("abc")\nshow sqrt(9)\nshow abs(-4)\nshow text(true)\nshow num("2.5")'), ["3", "3.0", "4", "true", "2.5"])

    def test_comment_and_escapes(self):
        self.assertEqual(self.output('# ignore\nshow "a\\nb" # comment'), ["a\nb"])

    def test_missing_end(self):
        with self.assertRaisesRegex(ArtinError, "expected end"):
            self.output("if true\nshow 1")

    def test_undefined_name(self):
        with self.assertRaisesRegex(ArtinError, "line 1: undefined name"):
            self.output("show missing")

    def test_arity(self):
        with self.assertRaisesRegex(ArtinError, "expects 1 arguments"):
            self.output("fun f(x)\nreturn x\nend\nshow f()")

    def test_strict_boolean(self):
        with self.assertRaisesRegex(ArtinError, "expected true or false"):
            self.output("if 1\nend")

    def test_invalid_repeat(self):
        with self.assertRaises(ArtinError):
            self.output("repeat -1 times\nend")

    def test_division_by_zero(self):
        with self.assertRaisesRegex(ArtinError, "line 1: division by zero"):
            self.output("show 1 / 0")

    def test_return_outside_function(self):
        with self.assertRaisesRegex(ArtinError, "return outside"):
            self.output("return 1")

    def test_step_limit(self):
        with self.assertRaisesRegex(ArtinError, "step limit"):
            run("while true\nend", step_limit=10)

    def test_no_python_import(self):
        with self.assertRaises(ArtinError):
            self.output('show __import__("os")')


if __name__ == "__main__":
    unittest.main()

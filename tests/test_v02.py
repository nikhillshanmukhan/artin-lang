import io
from pathlib import Path
import tempfile
import unittest
from artin import run, shell, ArtinError


class ArtinV02Tests(unittest.TestCase):
    def output(self, code, **kwargs):
        values = []
        run(code, values.append, **kwargs)
        return values

    def test_list(self):
        self.assertEqual(self.output('items = [1, 2, 3]\nitems[1] = 5\nappend(items, 9)\nshow items\nshow items[-1]'), ['[1, 5, 3, 9]', '9'])

    def test_dictionary(self):
        self.assertEqual(self.output('d = {"a": 2}\nd["b"] = true\nshow d["b"]\nshow keys(d)'), ['true', '["a", "b"]'])

    def test_nested_collection(self):
        self.assertEqual(self.output('x = [{"value": [1, 2]}]\nx[0]["value"][1] = 4\nshow x[0]["value"]'), ['[1, 4]'])

    def test_empty_and_trailing(self):
        self.assertEqual(self.output('show []\nshow {}\nshow [1,]\nshow {"x": 3,}'), ['[]', '{}', '[1]', '{"x": 3}'])

    def test_cycle(self):
        self.assertEqual(self.output('a = []\nappend(a, a)\nshow a\nshow a == a'), ['[<cycle>]', 'true'])

    def test_collection_equality(self):
        self.assertEqual(self.output('show [true] == [1]\nshow {"a": 1} == {"a": 1.0}'), ['false', 'true'])

    def test_for_range(self):
        self.assertEqual(self.output('total = 0\nfor n in range(1, 5)\ntotal = total + n\nend\nshow total'), ['10'])

    def test_for_dict(self):
        self.assertEqual(self.output('for k in {"x": 1, "y": 2}\nshow k\nend'), ['x', 'y'])

    def test_strings(self):
        self.assertEqual(self.output('show upper(trim(" hi "))\nshow lower("ARTIN")\nshow join("-", split("a,b", ","))\nshow replace("abc", "b", "X")\nshow "ABC"[1]'), ['HI', 'artin', 'a-b', 'aXc', 'B'])

    def test_input(self):
        self.assertEqual(self.output('name = input("Name? ")\nshow "Hi " + name\nshow int("5")', input_fn=lambda prompt: 'Ada'), ['Hi Ada', '5'])

    def test_files(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'example.txt'
            path = json.dumps(str(target))
            self.assertEqual(self.output(f'write_file({path}, "hello")\nshow read_file({path})'), ['hello'])
            self.assertEqual(target.read_text(), 'hello')

    def test_module(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'sub').mkdir()
            (root / 'helper.artin').write_text('base = 3\nfun add(n)\nreturn n + base\nend\n', encoding='utf-8')
            (root / 'sub' / 'main.artin').write_text('import "../helper.artin" as helper\nshow helper.add(4)\nshow helper.base', encoding='utf-8')
            main = root / 'sub' / 'main.artin'
            self.assertEqual(self.output(main.read_text(), source_path=main), ['7', '3'])

    def test_module_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'm.artin').write_text('show "loaded"\nvalue = 4', encoding='utf-8')
            self.assertEqual(self.output('import "m.artin" as a\nimport "m.artin" as b\nshow a.value + b.value', source_path=root/'main.artin'), ['loaded', '8'])

    def test_module_cycle(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'a.artin').write_text('import "main.artin" as main', encoding='utf-8')
            with self.assertRaisesRegex(ArtinError, 'circular module import'):
                self.output('import "a.artin" as a', source_path=root/'main.artin')

    def test_module_private(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'a.artin').write_text('_private = 9', encoding='utf-8')
            with self.assertRaisesRegex(ArtinError, 'no public member'):
                self.output('import "a.artin" as a\nshow a._private', source_path=root/'main.artin')

    def test_bad_index(self):
        with self.assertRaisesRegex(ArtinError, 'index out of range'):
            self.output('show [1][3]')

    def test_missing_key(self):
        with self.assertRaisesRegex(ArtinError, 'no key'):
            self.output('show {}["x"]')

    def test_bad_key(self):
        with self.assertRaisesRegex(ArtinError, 'expected text'):
            self.output('show {1: "x"}')

    def test_range_limit(self):
        with self.assertRaisesRegex(ArtinError, 'step limit'):
            self.output('show range(1000)', step_limit=10)

    def test_shell(self):
        lines = iter(['let n = 2','repeat 2 times','show n','end','show missing','show n',':quit'])
        output, errors = [], []
        shell(input_fn=lambda _: next(lines), output=output.append, error=errors.append)
        self.assertEqual(output[1:], ['2','2','2'])
        self.assertIn('undefined name', errors[0])

    def test_file_error(self):
        with tempfile.TemporaryDirectory() as folder:
            import json
            path = json.dumps(str(Path(folder)/'missing.txt'))
            with self.assertRaisesRegex(ArtinError, 'line 1'):
                self.output(f'show read_file({path})')


if __name__ == '__main__':
    unittest.main()

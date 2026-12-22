import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import artin
from artin_install import copy_executable, updated_path
from release_package import package, checksums


class StableTests(unittest.TestCase):
    def outputs(self, source):
        result = []
        for engine in ("tree", "vm"):
            out = []
            artin.run(source, output=out.append, engine=engine)
            result.append(out)
        self.assertEqual(*result)
        return result[0]

    def test_multiline_example(self):
        source = (Path(__file__).resolve().parents[1] / "examples/v1_quickstart.artin").read_text(encoding="utf-8")
        self.assertEqual(self.outputs(source), ["30", "1.0.0"])

    def test_multiline_nested(self):
        self.assertEqual(self.outputs('show (\n  [1, 2][0] +\n  {"a": 4}["a"]\n)\n'), ["5"])

    def test_invalid_delimiters(self):
        with self.assertRaisesRegex(artin.ArtinError, "unmatched delimiter"):
            artin.lex("show [1)")
        with self.assertRaises(artin.IncompleteBlock):
            artin.lex("show [1")

    def test_input_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "main.artin"
            p.write_bytes(b"12345")
            with self.assertRaises(artin.ArtinError):
                artin.read_program(p, 4)
            p.write_bytes(b"\xef\xbb\xbfshow 1")
            self.assertEqual(artin.read_program(p), "show 1")

    def test_source_limit(self):
        with patch.object(artin, "MAX_SOURCE_BYTES", 4):
            with self.assertRaises(artin.ArtinError):
                artin.lex("show 1")

    def test_tokens_include_newlines(self):
        with patch.object(artin, "MAX_TOKENS", 3):
            with self.assertRaisesRegex(artin.ArtinError, "token limit"):
                artin.lex("\n\n\n\n")

    def test_bytecode_size(self):
        with patch.object(artin, "MAX_BYTECODE_BYTES", 2):
            with self.assertRaises(artin.ArtinError):
                artin.load_bytecode("abc")

    def test_duplicate_json(self):
        with self.assertRaisesRegex(artin.ArtinError, "duplicate JSON key"):
            artin.load_bytecode('{"format":"ARTIN bytecode","version":1,"version":2,"instructions":[]}')

    def test_nested_instruction_budget(self):
        code = artin.compile_source("if true\n show 1\nend\n")
        with patch.object(artin, "MAX_INSTRUCTIONS", 2):
            with self.assertRaisesRegex(artin.ArtinError, "instruction limit"):
                artin.validate_bytecode(code)

    def test_bytecode_versions(self):
        doc = artin.bytecode_document(artin.compile_source("show 42\n"))
        for version in (1, 2):
            doc["version"] = version
            out = []
            artin.run_bytecode(artin.load_bytecode(json.dumps(doc)), output=out.append)
            self.assertEqual(out, ["42"])

    def test_invalid_step_limit(self):
        for limit in (0, -1, True, 3.5):
            with self.assertRaises(artin.ArtinError):
                artin.run("show 1", step_limit=limit)

    def test_large_range(self):
        for engine in ("tree", "vm"):
            with self.assertRaises(artin.ExecutionLimitError):
                artin.run("show range(1000000000000000000000000)", engine=engine)

    def test_atomic_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "bad.artin"
            output = Path(folder) / "program.artc"
            source.write_text("show [", encoding="utf-8")
            output.write_bytes(b"previous")
            proc = subprocess.run([sys.executable, str(Path(artin.__file__)), "compile", str(source), "-o", str(output)], capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(output.read_bytes(), b"previous")

    def test_package_manifest_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            p = root / artin.PACKAGE_DIRECTORY / "wrong"
            p.mkdir(parents=True)
            (p / "main.artin").write_text("show 1", encoding="utf-8")
            (p / artin.PACKAGE_MANIFEST).write_text(json.dumps({"name":"right","version":"1.0.0","entry":"main.artin"}), encoding="utf-8")
            with self.assertRaisesRegex(artin.ArtinError, "does not match"):
                artin.list_packages(root)

    def test_arithmetic_differential(self):
        rng = random.Random(2026)
        lines = []
        expected = []
        for _ in range(50):
            a, b, c = [rng.randint(1, 1000) for _ in range(3)]
            lines.append(f"show ({a} + {b}) * {c} - {b}")
            expected.append(str((a+b)*c-b))
        self.assertEqual(self.outputs("\n".join(lines)), expected)


class ReleaseTests(unittest.TestCase):
    def test_path_idempotence(self):
        directory = str(Path("example") / "bin")
        first = updated_path("first", directory)
        self.assertEqual(first, "first;" + directory)
        self.assertEqual(updated_path(first, directory), first)
        self.assertEqual(updated_path("", directory), directory)

    def test_copy_executable(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.exe"
            target = Path(folder) / "bin" / "artin.exe"
            source.write_bytes(b"new")
            copy_executable(source, target)
            self.assertEqual(target.read_bytes(), b"new")
            source.write_bytes(b"update")
            copy_executable(source, target)
            copy_executable(target, target)
            self.assertEqual(target.read_bytes(), b"update")

    def test_bundle_and_checksums(self):
        # A magic-byte fixture verifies packaging only, not executable behavior.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            exe = root / "artin.exe"
            exe.write_bytes(b"MZ fixture")
            first = package(exe, root / "first")
            second = package(exe, root / "second")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with zipfile.ZipFile(first) as archive:
                self.assertIn("SPECIFICATION.md", archive.namelist())
                self.assertIn("vscode/package.json", archive.namelist())
                self.assertIn("install.cmd", archive.namelist())
                self.assertEqual(archive.read("artin.exe"), exe.read_bytes())
            checksums(first.parent)
            sums = (first.parent / "SHA256SUMS.txt").read_text(encoding="ascii")
            self.assertIn(hashlib.sha256(first.read_bytes()).hexdigest() + "  " + first.name, sums)

    def test_source_install_rejects(self):
        result = subprocess.run([sys.executable, str(Path(artin.__file__)), "install"], capture_output=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()

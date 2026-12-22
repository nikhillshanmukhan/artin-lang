"""Build and optionally install ARTIN for the current Windows user."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv
from artin_install import add_to_user_path, copy_executable

ROOT = Path(__file__).resolve().parent
BUILD_ENV = ROOT / ".build-env"
DIST = ROOT / "dist"
EXE = DIST / "artin.exe"
VERSION = "1.1.0"
EXTENSION = f"artin-language.artin-{VERSION}"


def run(*args, capture=False, cwd=ROOT, input_text=None):
    args = [str(x) for x in args]
    print(">", subprocess.list2cmdline(args), flush=True)
    return subprocess.run(args, check=True, text=True, cwd=cwd,
                          encoding="utf-8", errors="replace",
                          capture_output=capture, input=input_text)


def smoke(executable):
    result = run(executable, "--version", capture=True)
    if result.stdout.strip() != f"ARTIN {VERSION}":
        raise RuntimeError("Executable reported an unexpected version")
    result = run(executable, "run", ROOT / "examples" / "hello.artin", capture=True)
    if result.stdout.strip() != "Hello, World!":
        raise RuntimeError("Executable failed the Hello World example")
    result = run(executable, "run", ROOT / "examples" / "features.artin", capture=True)
    if result.stdout.splitlines() != ["Total: 50", "120", "3", "2", "1", "Done!"]:
        raise RuntimeError("Executable failed the language features example")
    result = run(executable, "run", ROOT / "examples" / "objects.artin", capture=True)
    if result.stdout.splitlines() != ["USD", "150", "158", "Integer: 7", "Text: ARTIN"]:
        raise RuntimeError("Executable failed object-oriented example")
    result = run(executable, "run", ROOT / "examples" / "data_processing.artin", capture=True)
    if result.stdout.splitlines() != ["3", "85", "2024-02-29", '{"names": 3, "scores": [78, 92, 85]}']:
        raise RuntimeError("Executable failed data processing example")
    result = run(executable, "run", ROOT / "examples" / "database.artin", capture=True)
    if result.stdout.splitlines() != ["Alex", "92"]:
        raise RuntimeError("Executable failed SQLite example")
    result = run(executable, "run", ROOT / "examples" / "parallel.artin", capture=True)
    if result.stdout.splitlines() != ["42", "123", "81"]:
        raise RuntimeError("Executable failed parallel task example")
    import io
    from artin_lsp import write_message, read_message
    messages = io.BytesIO()
    for message in ({"id":1,"method":"initialize"}, {"id":2,"method":"shutdown"}, {"method":"exit"}):
        write_message(messages, {"jsonrpc":"2.0", **message})
    response = subprocess.run([str(executable),"lsp"],input=messages.getvalue(),
                              capture_output=True,check=True,timeout=30)
    if read_message(io.BytesIO(response.stdout))["result"]["serverInfo"]["version"] != VERSION:
        raise RuntimeError("Executable failed language server smoke test")
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        result = run(executable, "run", ROOT / "examples" / "native_functions.artin", capture=True)
        if result.stdout.splitlines() != ["Hello, ARTIN", "[3, 6, 7]", "3", "16"]:
            raise RuntimeError("Executable failed typed function example")
        result = run(executable, "debug", ROOT / "examples" / "hello.artin",
                     capture=True, input_text="q\n")
        if "Paused " not in result.stdout or "Debug session ended." not in result.stdout:
            raise RuntimeError("Executable failed debugger smoke test")
        result = run(executable, "run", ROOT / "examples" / "native_objects.artin", capture=True)
        if result.stdout.splitlines() != ["Count", "15", '{"Ada": 3, "Alex": 15, "Sam": 8}', "3", "[1, 2]"]:
            raise RuntimeError("Executable failed native object source smoke test")
        result = run(executable, "run", ROOT / "examples" / "native_inheritance.artin", capture=True)
        if result.stdout.splitlines() != ["6.25", "6.25", "4.5", "0.5"]:
            raise RuntimeError("Executable failed inheritance/decimal source smoke test")
        performance_c = Path(folder) / "performance.c"
        run(executable, "native", ROOT / "examples" / "native_performance.artin", "--emit-c", "-o", performance_c, capture=True)
        if "integer_range(" not in performance_c.read_text(encoding="utf-8"):
            raise RuntimeError("Executable failed native performance C generation")
        native_c = Path(folder) / "demo.c"
        run(executable, "native", ROOT / "examples" / "native_inheritance.artin", "--emit-c", "-o", native_c, capture=True)
        if "int main(void)" not in native_c.read_text(encoding="utf-8"):
            raise RuntimeError("Executable failed native C generation")
        target = Path(folder) / "hello.artc"
        run(executable, "compile", ROOT / "examples" / "hello.artin", "-o", target, capture=True)
        result = run(executable, "exec", target, capture=True)
        if result.stdout.strip() != "Hello, World!":
            raise RuntimeError("Executable failed compiled bytecode smoke test")
    print("Executable smoke tests passed.")


def build():
    if sys.platform != "win32":
        raise RuntimeError("Run this build on Windows to create a Windows executable.")
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
    if not (BUILD_ENV / "Scripts" / "python.exe").is_file():
        venv.EnvBuilder(with_pip=True).create(BUILD_ENV)
    python = BUILD_ENV / "Scripts" / "python.exe"
    # Install the packager into an isolated build environment.
    run(python, "-m", "pip", "install", "PyInstaller>=6.11,<7")
    run(python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
        "--console", "--noupx", "--name", "artin",
        "--distpath", DIST, "--workpath", ROOT / "build",
        "--specpath", ROOT / "build", ROOT / "artin.py")
    if not EXE.is_file():
        raise RuntimeError("Build did not produce artin.exe")
    smoke(EXE)
    print(f"Built {EXE}")


def install_extension():
    extension_root = Path.home() / ".vscode" / "extensions" / EXTENSION
    if extension_root.exists():
        print(f"VS Code extension already present: {extension_root}")
        return
    shutil.copytree(ROOT / "vscode", extension_root)
    print("ARTIN language support installed for standard VS Code. Restart VS Code to load it.")


def install(with_vscode):
    if sys.platform != "win32":
        raise RuntimeError("Installation is supported on Windows only.")
    smoke(EXE)
    directory = Path(os.environ["LOCALAPPDATA"]) / "ARTIN" / "bin"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "artin.exe"
    # Verify the source before replacing any older installation.
    copy_executable(EXE, target)
    add_to_user_path(directory)
    if with_vscode:
        install_extension()
    print(f"Installed {target}")
    print("Open a new terminal and run: artin --version")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "install", "build-and-install"])
    parser.add_argument("--vscode", action="store_true", help="install optional local VS Code support")
    args = parser.parse_args()
    try:
        if args.action in ("build", "build-and-install"):
            build()
        if args.action in ("install", "build-and-install"):
            if not EXE.is_file():
                raise RuntimeError("Build the executable first.")
            install(args.vscode)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"ARTIN setup failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

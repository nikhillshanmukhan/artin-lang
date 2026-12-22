# ARTIN 1.0 quick start

## Windows

Extract the Windows ZIP from the [release page](https://github.com/nikhillshanmukhan/artin-lang/releases). In PowerShell in the extracted directory:

```powershell
.\artin.exe --version
.\artin.exe run examples\v1_quickstart.artin
.\artin.exe install --vscode
```

Installation copies the executable to your user profile and adds it to your user PATH; administrator access is not required. Omit --vscode to install only the command, or use --no-path to skip PATH editing. Close and reopen your terminal. The executable includes its runtime; Python is not required. The binaries are unsigned.

## Linux and macOS

Extract the source archive and use Python 3.10 or later:

```sh
python3 artin.py --version
python3 artin.py run examples/v1_quickstart.artin
```

For the commands below, replace artin with python3 followed by the absolute path to artin.py if not using the Windows installed command.

## Create a project

```sh
artin init hello
cd hello
artin run main.artin
```

Replace main.artin with:

```text
fun total(a: integer, b: integer): integer
    return a + b
end

scores = [
    10,
    20,
    30
]
show total(scores[0], scores[1])
```

Run the program; it prints 30. Check and compile:

```sh
artin check main.artin --types
artin compile main.artin -o main.artc
artin exec main.artc
artin debug main.artin
```

Use the local package commands described in [REGISTRY.md](REGISTRY.md) and the standard modules in [STANDARD_LIBRARY.md](STANDARD_LIBRARY.md). For experimental native compilation, see [NATIVE.md](NATIVE.md); compiling native programs requires GCC or Clang. Learn the complete source syntax in [LANGUAGE.md](LANGUAGE.md).

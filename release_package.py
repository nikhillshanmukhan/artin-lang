"""Create deterministic Windows release ZIP and SHA-256 checksums."""
import argparse
import hashlib
from pathlib import Path
import shutil
import zipfile

from artin import VERSION

ROOT=Path(__file__).resolve().parent
DOCUMENTS=("README.md","LICENSE","LANGUAGE.md","SPECIFICATION.md","QUICKSTART.md",
           "CHANGELOG.md","STANDARD_LIBRARY.md","NATIVE.md","DEBUGGER.md","EDITOR.md","REGISTRY.md","SECURITY.md","PERFORMANCE.md")


def archive_entry(archive, name, data):
    entry=zipfile.ZipInfo(name, date_time=(1980,1,1,0,0,0))
    entry.compress_type=zipfile.ZIP_DEFLATED
    entry.external_attr=0o644<<16
    archive.writestr(entry,data)


def package(executable, output):
    output.mkdir(parents=True,exist_ok=True)
    executable=Path(executable)
    if not executable.is_file() or executable.read_bytes()[:2]!=b"MZ":
        raise ValueError("expected a Windows executable")
    name=f"ARTIN-{VERSION}-windows-x64"
    target=output/(name+".exe")
    if executable.resolve()!=target.resolve(): shutil.copyfile(executable,target)
    bundle=output/(name+".zip")
    with zipfile.ZipFile(bundle,"w") as archive:
        archive_entry(archive, "artin.exe", target.read_bytes())
        archive_entry(archive, "install.cmd", b'@echo off\r\n"%~dp0artin.exe" install\r\nexit /b %errorlevel%\r\n')
        for doc in DOCUMENTS:
            archive_entry(archive,doc,(ROOT/doc).read_bytes())
        for directory in ("examples","vscode","benchmarks"):
            root=ROOT/directory
            for path in sorted(root.rglob("*")):
                if path.is_file() and not path.is_symlink() and (directory=="vscode" or (directory=="examples" and path.suffix==".artin") or (directory=="benchmarks" and path.suffix in (".py",".json"))):
                    archive_entry(archive,path.relative_to(ROOT).as_posix(),path.read_bytes())
    return bundle


def checksums(output):
    files=[p for p in sorted(output.iterdir()) if p.is_file() and p.name!="SHA256SUMS.txt"]
    (output/"SHA256SUMS.txt").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in files),encoding="ascii")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable",type=Path)
    parser.add_argument("--output",type=Path,default=Path("release"))
    args=parser.parse_args()
    print(package(args.executable,args.output))
    checksums(args.output)

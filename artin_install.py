"""Per-user installation of the standalone Windows ARTIN release."""
import ctypes
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile


def normalize_path(value):
    return os.path.normcase(os.path.normpath(os.path.expandvars(value.strip().strip('"'))))


def updated_path(existing, directory):
    target=normalize_path(str(directory))
    if target in {normalize_path(p) for p in existing.split(";") if p.strip()}:
        return existing
    new=existing.rstrip(";")+(";" if existing.strip(";") else "")+str(directory)
    if len(new)>=32767:
        raise ValueError("User PATH is too long to safely update")
    return new


def add_to_user_path(directory):
    import winreg
    from ctypes import wintypes
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,"Environment",0,
                           winreg.KEY_QUERY_VALUE|winreg.KEY_SET_VALUE) as key:
        try:
            existing,value_type=winreg.QueryValueEx(key,"Path")
        except FileNotFoundError:
            existing,value_type="",winreg.REG_EXPAND_SZ
        if value_type not in (winreg.REG_SZ,winreg.REG_EXPAND_SZ):
            raise ValueError("Unexpected user PATH registry value type")
        new=updated_path(existing,directory)
        if new!=existing: winreg.SetValueEx(key,"Path",0,value_type,new)
    notify=ctypes.windll.user32.SendMessageTimeoutW
    notify.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPCWSTR,wintypes.UINT,wintypes.UINT,ctypes.POINTER(ctypes.c_size_t)]
    notify.restype=wintypes.LPARAM
    result=ctypes.c_size_t()
    notify(0xFFFF,0x001A,0,"Environment",0x0002,5000,ctypes.byref(result))


def copy_executable(source, target):
    source,target=Path(source).resolve(),Path(target)
    if target.is_symlink():
        raise ValueError("installation executable cannot be a symbolic link")
    if target.exists() and source==target.resolve():
        return
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        stage=Path(folder)/"artin.exe"
        shutil.copy2(source,stage)
        os.replace(stage,target)


def install_release(version,with_vscode=False,add_path=True):
    if sys.platform!="win32" or not getattr(sys,"frozen",False):
        raise ValueError("install requires the standalone Windows release; source users can run build-windows.cmd and install-windows.cmd")
    source=Path(sys.executable).resolve()
    if not os.environ.get("LOCALAPPDATA"):
        raise ValueError("Windows LOCALAPPDATA is not configured")
    directory=Path(os.environ["LOCALAPPDATA"])/"ARTIN"/"bin"
    extension_source=source.parent/"vscode"
    extension_target=Path.home()/".vscode"/"extensions"/f"artin-language.artin-{version}"
    if with_vscode and not extension_target.exists():
        try: metadata=json.loads((extension_source/"package.json").read_text(encoding="utf-8"))
        except (OSError,ValueError) as error:
            raise ValueError("VS Code extension missing; extract the full ARTIN release ZIP first") from error
        if metadata.get("publisher")!="artin-language" or metadata.get("name")!="artin" or metadata.get("version")!=version:
            raise ValueError("VS Code extension metadata does not match ARTIN release")
        for path in extension_source.rglob("*"):
            if path.is_symlink() or not path.resolve().is_relative_to(extension_source.resolve()):
                raise ValueError("invalid VS Code extension source path")
    target=directory/"artin.exe"
    copy_executable(source,target)
    if add_path: add_to_user_path(directory)
    if with_vscode and not extension_target.exists():
        extension_target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=extension_target.parent) as folder:
            stage=Path(folder)/"extension"
            shutil.copytree(extension_source,stage)
            stage.rename(extension_target)
    print(f"Installed {target}")
    if add_path: print("Open a new terminal and run: artin --version")
    if with_vscode: print("Restart VS Code to load ARTIN language support.")

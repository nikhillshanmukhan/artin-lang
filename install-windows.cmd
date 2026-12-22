@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0dist\artin.exe" (
    echo Run build-windows.cmd first.
    pause
    exit /b 1
)
where py >nul 2>nul
if errorlevel 1 (
    python windows_setup.py install --vscode
) else (
    py -3 windows_setup.py install --vscode
)
set "status=%errorlevel%"
if not "%status%"=="0" echo Installation failed. Review the message above.
pause
exit /b %status%

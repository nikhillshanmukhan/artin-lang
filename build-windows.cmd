@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python windows_setup.py build
) else (
    py -3 windows_setup.py build
)
set "status=%errorlevel%"
if not "%status%"=="0" echo Build failed. Review the message above.
if "%status%"=="0" echo Ready: %~dp0dist\artin.exe
pause
exit /b %status%

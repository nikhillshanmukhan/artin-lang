@echo off
where py >nul 2>nul
if errorlevel 1 (
    python "%~dp0artin.py" %*
) else (
    py -3 "%~dp0artin.py" %*
)
exit /b %errorlevel%

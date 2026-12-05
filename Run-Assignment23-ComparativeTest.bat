@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>nul
    if errorlevel 1 goto python_missing
    py -3 "%~dp0comparative_test.py" %*
    goto finished
)

where python >nul 2>nul
if errorlevel 1 goto python_missing
python -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 goto python_missing
python "%~dp0comparative_test.py" %*
goto finished

:python_missing
echo Assignment 23 requires Python 3.10 or newer.
echo Install Python for your Windows user from https://www.python.org/downloads/windows/
echo Select "Add python.exe to PATH", then run this launcher again.
echo No administrator privileges or pip packages are required.

:finished
if errorlevel 1 pause
endlocal

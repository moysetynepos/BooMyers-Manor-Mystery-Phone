@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 8))" >nul 2>nul
    if not errorlevel 1 (
        py -3 diagnostic.py
        goto finish
    )
)

where python >nul 2>nul
if not errorlevel 1 (
    python -c "import sys; raise SystemExit(sys.version_info < (3, 8))" >nul 2>nul
    if not errorlevel 1 (
        python diagnostic.py
        goto finish
    )
)

echo Python 3.8 or newer is required but was not found.
echo Install Python 3 from https://www.python.org/downloads/windows/
echo During setup, select "Add python.exe to PATH". Administrator access is not required.

:finish
echo.
pause

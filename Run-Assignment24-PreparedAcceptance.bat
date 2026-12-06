@echo off
setlocal
cd /d "%~dp0"
py -3 prepared_adventure_acceptance.py
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (
  echo The offline prepared-adventure acceptance passed.
) else (
  echo The offline acceptance did not pass. Use the report path printed above.
)
pause
exit /b %RESULT%

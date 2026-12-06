@echo off
setlocal
cd /d "%~dp0"
py -3 mobile_interface_acceptance.py
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (
  echo The provider-free mobile acceptance passed.
) else (
  echo The mobile acceptance did not pass. Keep the report path printed above.
)
pause
exit /b %RESULT%

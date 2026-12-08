@echo off
setlocal
cd /d "%~dp0"
py -3 audio_production_acceptance.py
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (
  echo The Assignment 26 offline audio-production acceptance passed.
) else (
  echo The Assignment 26 audio-production acceptance did not pass. Keep the report path printed above.
)
exit /b %RESULT%

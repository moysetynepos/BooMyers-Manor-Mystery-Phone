@echo off
setlocal
cd /d "%~dp0"
py -3 mobile_interface_preview.py %*
set "RESULT=%ERRORLEVEL%"
echo.
if not "%RESULT%"=="0" (
  echo The local preview stopped with an error. Read the message above.
)
pause
exit /b %RESULT%

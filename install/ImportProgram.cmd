@echo off
setlocal
pushd "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ImportProgram.ps1" "%~1"
set "rc=%ERRORLEVEL%"
popd
pause
exit /b %rc%

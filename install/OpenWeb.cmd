@echo off
setlocal
set "POLARSIM_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if defined PROCESSOR_ARCHITEW6432 set "POLARSIM_POWERSHELL=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
chcp 65001 >nul
"%POLARSIM_POWERSHELL%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0OpenWeb.ps1" %*
set "POLARSIM_WEB_EXIT=%errorlevel%"
if not "%POLARSIM_INSTALL_NO_PAUSE%"=="1" pause
endlocal & exit /b %POLARSIM_WEB_EXIT%

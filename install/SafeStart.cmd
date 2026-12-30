@echo off
setlocal
title PolarSim - Safe Start
chcp 65001 >nul
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0SafeStart.ps1" %*
set "POLARSIM_EXIT=%errorlevel%"
if not "%POLARSIM_INSTALL_NO_PAUSE%"=="1" pause
endlocal & exit /b %POLARSIM_EXIT%

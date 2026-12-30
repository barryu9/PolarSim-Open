@echo off
setlocal
title PolarSim - Windows Installer
echo ============================================================
echo PolarSim Windows x64 Installer
echo Keep this window open. Installation progress will appear below.
echo ============================================================
set "POLARSIM_INSTALL_LAUNCH_LOG=%TEMP%\PolarSim-install-launch.log"
>> "%POLARSIM_INSTALL_LAUNCH_LOG%" echo [%DATE% %TIME%] Starting "%~dp0Install.cmd"
set "POLARSIM_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if defined PROCESSOR_ARCHITEW6432 set "POLARSIM_POWERSHELL=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%POLARSIM_POWERSHELL%" goto missing_powershell
if not exist "%~dp0Install.ps1" goto missing_script
chcp 65001 >nul
"%POLARSIM_POWERSHELL%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install.ps1" %*
set "POLARSIM_INSTALL_EXIT=%errorlevel%"
if "%POLARSIM_INSTALL_EXIT%"=="0" goto success
echo.
echo Installation FAILED. Exit code: %POLARSIM_INSTALL_EXIT%
echo See the error above and installation.log beside Install.cmd.
goto finished
:missing_powershell
echo ERROR: Windows PowerShell was not found:
echo "%POLARSIM_POWERSHELL%"
set "POLARSIM_INSTALL_EXIT=1"
goto finished
:missing_script
echo ERROR: Install.ps1 is missing. Extract the complete ZIP first.
set "POLARSIM_INSTALL_EXIT=1"
goto finished
:success
echo.
echo Installer finished successfully. See the Web address above.
:finished
>> "%POLARSIM_INSTALL_LAUNCH_LOG%" echo [%DATE% %TIME%] Exit code: %POLARSIM_INSTALL_EXIT%
echo Launcher log: "%POLARSIM_INSTALL_LAUNCH_LOG%"
echo.
if not "%POLARSIM_INSTALL_NO_PAUSE%"=="1" pause
endlocal & exit /b %POLARSIM_INSTALL_EXIT%

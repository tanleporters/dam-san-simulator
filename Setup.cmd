@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set RESULT=%errorlevel%
if not defined SETUP_NOPAUSE pause
exit /b %RESULT%

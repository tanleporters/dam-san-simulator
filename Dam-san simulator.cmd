@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Chua cai dat. Xem README.md, muc Cai dat.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m translator

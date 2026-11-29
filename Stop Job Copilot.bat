@echo off
rem Double-click to stop Job Copilot on Windows.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0jc.ps1" stop
echo.
pause

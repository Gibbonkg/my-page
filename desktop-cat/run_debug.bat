@echo off
rem Same as run.bat, but runs in this console window so errors are visible.
cd /d "%~dp0"
call setup.bat || goto :end
echo Starting Savva... (quit from the tray menu or close this window)
.venv\Scripts\python.exe -m savva
:end
pause

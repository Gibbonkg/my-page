@echo off
rem Savva - desktop cat. Double-click to start (no console).
cd /d "%~dp0"
call setup.bat || goto :fail
start "" .venv\Scripts\pythonw.exe run_cat.pyw
exit /b 0
:fail
echo Setup failed, see the messages above.
pause
exit /b 1

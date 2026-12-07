@echo off
rem Ryzhik - desktop cat. First run creates .venv and installs dependencies.
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install it:  winget install Python.Python.3.12
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo Creating virtual environment...
  py -3 -m venv .venv || goto :fail
)
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto :fail
start "" .venv\Scripts\pythonw.exe run_cat.pyw
exit /b 0
:fail
echo Setup failed, see the messages above.
pause
exit /b 1

@echo off
rem Savva - desktop cat. First run creates .venv and installs dependencies.
cd /d "%~dp0"
call :findpy || goto :nopy
if not exist .venv\Scripts\python.exe (
  echo Creating virtual environment...
  %PY% -m venv .venv || goto :fail
)
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto :fail
start "" .venv\Scripts\pythonw.exe run_cat.pyw
exit /b 0

:findpy
where py >nul 2>nul && (set "PY=py -3" & exit /b 0)
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && (set "PY=python" & exit /b 0)
exit /b 1

:nopy
echo Python 3.10+ not found. Install it, then reopen the terminal:
echo     winget install Python.Python.3.12
pause
exit /b 1

:fail
echo Setup failed, see the messages above.
pause
exit /b 1

@echo off
rem Prepares .venv (installs Python via winget if needed). Called by run.bat / run_debug.bat.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto :deps

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
if defined PY goto :mkvenv

echo Python not found - installing Python 3.12 with winget (one time, ~1-2 min)...
where winget >nul 2>nul || goto :nowinget
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
  set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
  goto :mkvenv
)
echo Python was installed, but not where expected. Close this terminal, open a new one and run again.
exit /b 1

:nowinget
echo winget is not available. Install Python 3.12 from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH"), then run this again.
exit /b 1

:mkvenv
echo Creating virtual environment...
%PY% -m venv .venv || exit /b 1

:deps
echo Installing dependencies (first run only takes a while)...
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || exit /b 1
exit /b 0

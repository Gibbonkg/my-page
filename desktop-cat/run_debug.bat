@echo off
rem Same as run.bat, but runs in this console window so errors are visible.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto :deps
where py >nul 2>nul && (set "PY=py -3" & goto :mkvenv)
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && (set "PY=python" & goto :mkvenv)
echo Python 3.10+ not found. Install it, then reopen the terminal:
echo     winget install Python.Python.3.12
goto :end
:mkvenv
echo Creating virtual environment...
%PY% -m venv .venv || goto :end
:deps
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto :end
echo Starting Savva... (close this window or use the tray menu to quit)
.venv\Scripts\python.exe -m savva
:end
pause

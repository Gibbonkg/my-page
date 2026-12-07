@echo off
rem Same as run.bat, but runs in this console window so errors are visible.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || goto :end
)
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto :end
.venv\Scripts\python.exe -m ryzhik
:end
pause

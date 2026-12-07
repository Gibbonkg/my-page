@echo off
rem One click: stop old Savva, update, install, create desktop shortcut, start.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 pause

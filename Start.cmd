@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist ".venv\Scripts\python.exe" (
  call Install.cmd
  exit /b
)
".venv\Scripts\python.exe" studio.py --open
if errorlevel 1 pause

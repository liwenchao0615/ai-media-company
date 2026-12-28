@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist ".venv\Scripts\python.exe" (
  echo Please run Install.cmd first.
  pause
  exit /b 1
)
echo Installing the optional local writing model. Approx. 1.12 GB.
".venv\Scripts\python.exe" setup_model.py
pause

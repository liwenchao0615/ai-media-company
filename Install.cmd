@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
where py >nul 2>&1
if errorlevel 1 (
  python bootstrap.py --open
) else (
  py -3.12 bootstrap.py --open
)
if errorlevel 1 (
  echo Installation failed. Check your Python 3.12 x64, network or port 8797.
  pause
)

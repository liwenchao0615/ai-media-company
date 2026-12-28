@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
where py >nul 2>&1
if errorlevel 1 (
  python release.py --install-skill
) else (
  py -3.12 release.py --install-skill
)
if errorlevel 1 (
  echo Existing installations will not be overwritten.
  pause
  exit /b 1
)
call "%USERPROFILE%\.agents\skills\ai-media-company\Install.cmd"

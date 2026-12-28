@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call "%~dp0install.cmd"
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" mc.py serve --open
pause

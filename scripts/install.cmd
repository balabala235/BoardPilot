@echo off
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
cd frontend
call npm.cmd ci --ignore-scripts --no-audit --no-fund || exit /b 1
call npm.cmd run build

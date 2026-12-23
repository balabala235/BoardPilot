@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call scripts\install.cmd
if not exist frontend\dist\index.html call scripts\install.cmd
if not exist frontend\dist\index.html goto failed
.venv\Scripts\python.exe -X utf8 -m backend.server
if not errorlevel 1 exit /b 0
:failed
echo Startup failed. Check Python, Node and scripts\install.cmd
pause
exit /b 1

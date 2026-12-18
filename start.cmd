@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto failed
if not exist .venv\ready (
 .venv\Scripts\python.exe -m pip install -r requirements.txt
 if errorlevel 1 goto failed
 echo ok>.venv\ready
)
.venv\Scripts\python.exe run.py
if errorlevel 1 goto failed
exit /b
:failed
echo Check Python 3.11-3.13 and internet connection.
pause

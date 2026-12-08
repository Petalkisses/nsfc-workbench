@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Run the installer first.
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0deploy.py" open %*
if errorlevel 1 pause

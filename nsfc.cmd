@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Missing .venv. See README.md for setup.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0workbench.py" %*

@echo off
python -X utf8 "%~dp0deploy.py" setup
if errorlevel 1 (
  if /i not "%~1"=="--no-pause" pause
  exit /b 1
)

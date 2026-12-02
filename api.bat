@echo off
REM Start the Libra TTS HTTP API (Windows Command Prompt).
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%venv\Scripts\python.exe"

if not exist "%PY%" (
  echo error: venv not found. Run setup.bat first.
  exit /b 1
)

"%PY%" "%ROOT%run.py" api

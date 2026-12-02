@echo off
REM Serve the Libra TTS web UI (Windows Command Prompt).
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%venv\Scripts\python.exe"

if not exist "%PY%" (
  echo error: venv not found. Run setup.bat first.
  exit /b 1
)

"%PY%" "%ROOT%run.py" web

@echo off
REM Serve the accurate Whisper STT web UI (Windows Command Prompt).
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%venv\Scripts\python.exe"

if not exist "%PY%" (
  echo error: venv not found. Run setup.bat first.
  exit /b 1
)

"%PY%" "%ROOT%run.py" web
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo.
  echo The web UI stopped with exit code %EXIT_CODE%.
)
endlocal & exit /b %EXIT_CODE%

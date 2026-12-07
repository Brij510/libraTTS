@echo off
REM Start the accurate Whisper STT API (Windows Command Prompt).
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%venv\Scripts\python.exe"

if not exist "%PY%" (
  echo error: venv not found. Run setup.bat first.
  exit /b 1
)

"%PY%" "%ROOT%run.py" api
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo.
  echo The API stopped with exit code %EXIT_CODE%.
)
endlocal & exit /b %EXIT_CODE%

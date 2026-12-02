@echo off
REM Create the Python environment, install Libra TTS, download the model and
REM render the test takes through the API.
REM Windows Command Prompt.
REM   setup.bat [--skip-model] [--skip-tests]
setlocal
set "ROOT=%~dp0"
set "VENV=%ROOT%venv"
set "PY=%VENV%\Scripts\python.exe"

set "SKIP_MODEL=0"
set "SKIP_TESTS=0"
for %%A in (%*) do (
  if /I "%%A"=="--skip-model" set "SKIP_MODEL=1"
  if /I "%%A"=="--skip-tests" set "SKIP_TESTS=1"
)

where python >nul 2>nul
if errorlevel 1 (
  echo error: python not found.
  echo Install Python 3.10 or newer from python.org and tick "Add python.exe to PATH".
  exit /b 1
)

echo [1/5] Creating the virtual environment in %VENV%
python -m venv "%VENV%"
if errorlevel 1 exit /b 1

echo [2/5] Upgrading pip
"%PY%" -m pip install --upgrade pip

echo [3/5] Installing libra-tts (ONNX Runtime + Japanese front end) and the API dependencies
"%PY%" -m pip install "libra-tts[onnx,ja] @ https://github.com/ekambrar100/Libra-TTS/archive/refs/heads/main.zip" fastapi uvicorn
if errorlevel 1 exit /b 1

if "%SKIP_MODEL%"=="0" (
  echo [4/5] Downloading the model (1-2 GB, once) and verifying the install
  "%PY%" -m libra_tts.cli --list
  if errorlevel 1 exit /b 1
) else (
  echo [4/5] Skipping the model download (it happens on the first api.bat instead)
)

if "%SKIP_TESTS%"=="0" (
  echo [5/5] Starting the API, checking it and rendering the test takes
  "%PY%" "%ROOT%run.py" test
  if errorlevel 1 exit /b 1
) else (
  echo [5/5] Skipping the test takes (run "python run.py test" later)
)

echo.
echo Setup complete.
echo.
echo   Start the API : api.bat    (Linux/macOS: ./api.sh)
echo   Start the web : web.bat    (Linux/macOS: ./web.sh)
echo.
echo   API  http://127.0.0.1:8000    interactive docs at /docs
echo   Web  http://127.0.0.1:8080
endlocal

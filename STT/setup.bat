@echo off
REM Create the Python environment, install the Whisper STT dependencies,
REM download openai/whisper-small and transcribe the sample through the API.
REM Windows Command Prompt.
REM   setup.bat [--skip-model] [--skip-tests]
REM   setup.bat [--python <path-to-python.exe>] [--skip-model] [--skip-tests]
setlocal EnableExtensions

set "ROOT=%~dp0"
set "VENV=%ROOT%venv"
set "PY=%VENV%\Scripts\python.exe"
set "PYTHON_EXE="
set "PYTHON_VERSION="
set "PYTHON_OVERRIDE="
set "SKIP_MODEL=0"
set "SKIP_TESTS=0"
set "EXIT_CODE=0"

:parse_args
if "%~1"=="" goto :args_done
if /I "%~1"=="--skip-model" goto :parse_skip_model
if /I "%~1"=="--skip-tests" goto :parse_skip_tests
if /I "%~1"=="--python" goto :parse_python
if /I "%~1"=="--help" goto :args_help
if /I "%~1"=="-h" goto :args_help
echo error: unknown option "%~1"
goto :args_error

:parse_skip_model
set "SKIP_MODEL=1"
shift
goto :parse_args

:parse_skip_tests
set "SKIP_TESTS=1"
shift
goto :parse_args

:parse_python
if "%~2"=="" goto :args_python_error
set "PYTHON_OVERRIDE=%~2"
shift
shift
goto :parse_args

:args_python_error
echo error: --python needs the path to a Python executable.
goto :args_error

:args_help
echo Usage: setup.bat [--python ^<path^>] [--skip-model] [--skip-tests]
echo.
echo   --python ^<path^>  Use this Python 3.11-3.14 executable.
echo   --skip-model      Do not download the model during setup.
echo   --skip-tests      Do not transcribe the sample during setup.
endlocal & exit /b 0

:args_error
echo Run setup.bat --help for usage.
endlocal & exit /b 1

:args_done
call :find_python
if not defined PYTHON_EXE goto :no_python

echo Using %PYTHON_EXE% - Python %PYTHON_VERSION%

REM Recreate the environment. This also removes a venv made with an
REM incompatible interpreter, which otherwise leaves stale packages behind.
echo [1/6] Creating a fresh virtual environment in %VENV%
if exist "%VENV%" (
  rmdir /s /q "%VENV%"
  if exist "%VENV%" (
    echo error: could not remove the old virtual environment.
    echo        Close any running API/web process and try again.
    goto :failed
  )
)
"%PYTHON_EXE%" -m venv "%VENV%"
if errorlevel 1 (
  echo error: could not create the virtual environment.
  goto :failed
)
if not exist "%PY%" (
  echo error: the virtual environment was created without "%PY%".
  goto :failed
)

echo [2/6] Upgrading pip
"%PY%" -m pip --version >nul 2>&1
if errorlevel 1 "%PY%" -m ensurepip --upgrade
"%PY%" -m pip install --upgrade pip
if errorlevel 1 (
  echo error: could not upgrade pip.
  goto :failed
)

echo [3/6] Installing torch, transformers, FastAPI and the audio dependencies
"%PY%" -m pip install -r "%ROOT%requirements.txt"
if errorlevel 1 (
  echo error: dependency installation failed.
  goto :failed
)

echo [4/6] Verifying the installed packages
"%PY%" -c "import torch, transformers, accelerate, fastapi, uvicorn, soundfile, scipy, numpy, av, multipart, huggingface_hub, websockets; print('Dependencies verified.')"
if errorlevel 1 (
  echo error: package verification failed.
  goto :failed
)

if "%SKIP_MODEL%"=="1" goto :skip_model
:download_model
echo [5/6] Downloading openai/whisper-small (about 1 GB, once)
"%PY%" -c "import os; from huggingface_hub import snapshot_download; snapshot_download(os.environ.get('STT_MODEL') or 'openai/whisper-small', ignore_patterns=['.gitattributes']); print('Model snapshot ready.')"
if errorlevel 1 (
  echo error: the model download failed.
  goto :failed
)
goto :model_done

:skip_model
echo [5/6] Skipping the model download - it happens on the first api.bat instead

:model_done
if "%SKIP_TESTS%"=="1" goto :skip_tests
echo [6/6] Starting the API, checking it and transcribing the sample
"%PY%" "%ROOT%run.py" test
if errorlevel 1 (
  echo error: the API test run failed.
  goto :failed
)
goto :tests_done

:skip_tests
echo [6/6] Skipping the sample transcription - run "python run.py test" later

:tests_done
echo.
echo Setup complete.
echo.
echo   Start the API : api.bat    - Linux/macOS: ./api.sh
echo   Start the web : web.bat    - Linux/macOS: ./web.sh
echo.
echo   API  http://127.0.0.1:8001    interactive docs at /docs
echo   Web  http://127.0.0.1:8081
echo.
echo The first API start downloads the model if you used --skip-model. CPU
echo transcription is slower than real time; a CUDA GPU is much faster.
endlocal & exit /b 0

:no_python
echo error: no supported Python interpreter was found.
echo.
echo Libra STT needs Python 3.11-3.14. Install one and run setup.bat again:
echo   winget install --exact --id Python.Python.3.13
echo.
echo Or install uv, which can provide a project-local Python automatically:
echo   winget install --exact --id astral-sh.uv
echo   uv python install 3.13
echo.
echo If Python is already installed, select it explicitly:
echo   setup.bat --python "C:\Path\To\Python\python.exe"
endlocal & exit /b 1

:failed
set "EXIT_CODE=1"
echo.
echo Setup failed. Fix the problem above and run setup.bat again.
endlocal & exit /b %EXIT_CODE%

:find_python
REM An explicit path always wins.
if defined PYTHON_OVERRIDE (
  call :try_python "%PYTHON_OVERRIDE%"
  if not defined PYTHON_EXE (
    echo error: the selected Python is not a working Python 3.11-3.14 interpreter.
    exit /b 1
  )
  exit /b 0
)

REM Prefer the newest installed version, starting with the Python launcher.
where py >nul 2>&1
if not errorlevel 1 (
  for %%V in (3.14 3.13 3.12 3.11) do (
    if not defined PYTHON_EXE call :find_with_py %%V
  )
)

REM Then check interpreters already on PATH.
for %%C in (python3.14 python3.13 python3.12 python3.11 python3 python) do (
  if not defined PYTHON_EXE call :find_on_path %%C
)

REM uv can download and locate a compatible managed interpreter.
where uv >nul 2>&1
if not errorlevel 1 (
  for %%V in (3.14 3.13 3.12 3.11) do (
    if not defined PYTHON_EXE call :find_with_uv %%V
  )
)
exit /b 0

:find_with_py
for /f "usebackq delims=" %%P in (`py -%~1 -c "import sys; print(sys.executable)" 2^>nul`) do (
  if not defined PYTHON_EXE call :try_python "%%P"
)
exit /b 0

:find_on_path
for /f "usebackq delims=" %%P in (`where %~1 2^>nul`) do (
  if not defined PYTHON_EXE call :try_python "%%P"
)
exit /b 0

:find_with_uv
REM Prefer an interpreter uv already has.
for /f "usebackq delims=" %%P in (`uv python find %~1 --no-project 2^>nul`) do (
  if not defined PYTHON_EXE call :try_python "%%P"
)
if defined PYTHON_EXE exit /b 0

REM Otherwise let uv download a compatible managed interpreter.
echo Installing Python %~1 with uv...
uv python install %~1 --no-progress
if errorlevel 1 exit /b 1
for /f "usebackq delims=" %%P in (`uv python find %~1 --no-project 2^>nul`) do (
  if not defined PYTHON_EXE call :try_python "%%P"
)
exit /b 0

:try_python
REM Capture the version through a temporary file. Quoting an executable path
REM directly inside FOR /F is unreliable on Windows when the path has spaces.
set "VERSION_FILE=%TEMP%\libra-stt-python-%RANDOM%.txt"
"%~1" -c "import sys; raise SystemExit(0 if (3, 11) <= sys.version_info[:2] <= (3, 14) else 1)" >nul 2>&1
if errorlevel 1 (
  del /q "%VERSION_FILE%" >nul 2>&1
  exit /b 1
)
"%~1" -c "import sys; print(str(sys.version_info.major) + '.' + str(sys.version_info.minor))" > "%VERSION_FILE%" 2>nul
if errorlevel 1 (
  del /q "%VERSION_FILE%" >nul 2>&1
  exit /b 1
)
for /f "usebackq delims=" %%V in ("%VERSION_FILE%") do set "PYTHON_VERSION=%%V"
del /q "%VERSION_FILE%" >nul 2>&1
if not defined PYTHON_VERSION exit /b 1
set "PYTHON_EXE=%~1"
exit /b 0

#!/usr/bin/env bash
# Create the Python environment, install the Whisper STT dependencies, download
# openai/whisper-small and transcribe the sample through the API.
# Linux / macOS (bash 3.2+)   Windows: use setup.bat
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/venv"
PYTHON_BIN="$VENV/bin/python"
SKIP_MODEL=0
SKIP_TESTS=0
PYTHON_OVERRIDE=""

usage() {
  cat <<'EOF'
Usage: ./setup.sh [--python <path>] [--skip-model] [--skip-tests]

  --python <path>  Use this Python 3.11-3.14 executable.
  --skip-model     Do not download openai/whisper-small during setup.
  --skip-tests     Do not run the sample transcription during setup.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-model) SKIP_MODEL=1; shift ;;
    --skip-tests) SKIP_TESTS=1; shift ;;
    --python)
      if [[ $# -lt 2 ]]; then
        echo "error: --python needs the path to a Python executable."
        exit 1
      fi
      PYTHON_OVERRIDE="$2"
      shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "error: unknown option: $1"
      usage
      exit 1
      ;;
  esac
done

# Whisper, Transformers 4.x and their wheels are tested on Python 3.11-3.14.
check_python() {
  "$1" -c 'import sys; raise SystemExit(0 if (3, 11) <= sys.version_info[:2] <= (3, 14) else 1)' >/dev/null 2>&1
}

find_python() {
  if [[ -n "$PYTHON_OVERRIDE" ]]; then
    if check_python "$PYTHON_OVERRIDE"; then
      echo "$PYTHON_OVERRIDE"
      return 0
    fi
    return 1
  fi

  for candidate in ${PYTHON:-} python3.14 python3.13 python3.12 python3.11 python3 python; do
    [ -n "$candidate" ] || continue
    command -v "$candidate" >/dev/null 2>&1 || continue
    if check_python "$candidate"; then
      echo "$candidate"
      return 0
    fi
  done

  # uv can locate or download a project-local interpreter when the system
  # Python is too old or missing.
  if command -v uv >/dev/null 2>&1; then
    for version in 3.14 3.13 3.12 3.11; do
      local path
      if path="$(uv python find "$version" --no-project 2>/dev/null)" && check_python "$path"; then
        echo "$path"
        return 0
      fi
      echo "Installing Python $version with uv..." >&2
      if uv python install "$version" --no-progress >/dev/null 2>&1; then
        if path="$(uv python find "$version" --no-project 2>/dev/null)" && check_python "$path"; then
          echo "$path"
          return 0
        fi
      fi
    done
  fi
  return 1
}

PYTHON="$(find_python || true)"
if [[ -z "$PYTHON" ]]; then
  echo "error: no supported Python interpreter found."
  echo
  echo "Libra STT needs Python 3.11-3.14. Install one (python.org, Homebrew"
  echo "'brew install python@3.13', or your package manager) and try again."
  echo
  echo "Or install uv, which can provide a managed Python automatically:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  echo "  uv python install 3.13"
  echo
  echo "If Python is already installed, select it explicitly:"
  echo "  ./setup.sh --python /path/to/python3.13"
  exit 1
fi
echo "Using $PYTHON ($("$PYTHON" -V 2>&1))"

echo "[1/6] Creating a fresh virtual environment in $VENV"
if [[ -e "$VENV" ]]; then
  rm -rf "$VENV"
fi
"$PYTHON" -m venv "$VENV"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "error: the virtual environment was created without $PYTHON_BIN."
  exit 1
fi

echo "[2/6] Upgrading pip"
"$PYTHON_BIN" -m pip --version >/dev/null 2>&1 || "$PYTHON_BIN" -m ensurepip --upgrade
"$PYTHON_BIN" -m pip install --upgrade pip

echo "[3/6] Installing torch, transformers, FastAPI and the audio dependencies"
"$PYTHON_BIN" -m pip install -r "$ROOT/requirements.txt"

echo "[4/6] Verifying the installed packages"
"$PYTHON_BIN" -c "import torch, transformers, accelerate, fastapi, uvicorn, soundfile, scipy, numpy, av, multipart, huggingface_hub, websockets; print('Dependencies verified.')"

if [[ "$SKIP_MODEL" -eq 0 ]]; then
  echo "[5/6] Downloading openai/whisper-small (about 1 GB, once)"
  STT_MODEL="${STT_MODEL:-openai/whisper-small}" "$PYTHON_BIN" -c \
    "import os; from huggingface_hub import snapshot_download; snapshot_download(os.environ['STT_MODEL'], ignore_patterns=['.gitattributes']); print('Model snapshot ready.')"
else
  echo "[5/6] Skipping the model download (it happens on the first ./api.sh instead)"
fi

if [[ "$SKIP_TESTS" -eq 0 ]]; then
  echo "[6/6] Starting the API, checking it and transcribing the sample"
  "$PYTHON_BIN" "$ROOT/run.py" test
else
  echo "[6/6] Skipping the sample transcription (run 'python run.py test' later)"
fi

cat <<'EOF'

Setup complete.

  Start the API : ./api.sh      (Windows: api.bat)
  Start the web : ./web.sh      (Windows: web.bat)

  API  http://127.0.0.1:8001    interactive docs at /docs
  Web  http://127.0.0.1:8081

The first API start downloads the model if you used --skip-model. CPU
transcription is slower than real time; a CUDA GPU is much faster.
EOF

#!/usr/bin/env bash
# Create the Python environment, install Libra TTS, download the model and
# render the test takes through the API.
# Linux / macOS (bash 3.2+)   Windows: use setup.bat
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/venv"
PYTHON_BIN="$VENV/bin/python"
SKIP_MODEL=0
SKIP_TESTS=0

for arg in "$@"; do
  case "$arg" in
    --skip-model) SKIP_MODEL=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    *) echo "unknown option: $arg"; echo "usage: ./setup.sh [--skip-model] [--skip-tests]"; exit 1 ;;
  esac
done

# Pick a Python supported by the ONNX Runtime wheels (3.10 through 3.14).
# macOS ships 3.9 with the command line tools.
find_python() {
  for candidate in ${PYTHON:-} python3.14 python3.13 python3.12 python3.11 python3.10 python3 python; do
    [ -n "$candidate" ] || continue
    command -v "$candidate" >/dev/null 2>&1 || continue
    if "$candidate" -c 'import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)' 2>/dev/null; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON="$(find_python || true)"
if [ -z "$PYTHON" ]; then
  echo "error: no supported Python interpreter found."
  echo "Libra TTS needs Python 3.10-3.14; ONNX Runtime does not yet publish"
  echo "wheels for Python 3.15 and newer."
  echo "Install Python 3.10-3.14 (python.org, Homebrew 'brew install python') and try again."
  exit 1
fi
echo "Using $PYTHON ($("$PYTHON" -V 2>&1))"

echo "[1/5] Creating a fresh virtual environment in $VENV"
if [ -e "$VENV" ]; then
  rm -rf "$VENV"
fi
"$PYTHON" -m venv "$VENV"

echo "[2/5] Upgrading pip"
"$PYTHON_BIN" -m pip install --upgrade pip

echo "[3/5] Installing libra-tts (ONNX Runtime + Japanese front end) and the API dependencies"
"$PYTHON_BIN" -m pip install \
  "libra-tts[onnx,ja] @ https://github.com/ekambrar100/Libra-TTS/archive/refs/heads/main.zip" \
  fastapi uvicorn

if [[ "$SKIP_MODEL" -eq 0 ]]; then
  echo "[4/5] Downloading the model (1-2 GB, once) and verifying the install"
  "$PYTHON_BIN" -m libra_tts.cli --list
else
  echo "[4/5] Skipping the model download (it happens on the first ./api.sh instead)"
fi

if [[ "$SKIP_TESTS" -eq 0 ]]; then
  echo "[5/5] Starting the API, checking it and rendering the test takes"
  "$PYTHON_BIN" "$ROOT/run.py" test
else
  echo "[5/5] Skipping the test takes (run 'python run.py test' later)"
fi

cat <<EOF

Setup complete.

  Start the API : ./api.sh      (Windows: api.bat)
  Start the web : ./web.sh      (Windows: web.bat)

  API  http://127.0.0.1:8000    interactive docs at /docs
  Web  http://127.0.0.1:8080
EOF

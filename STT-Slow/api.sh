#!/usr/bin/env bash
# Start the accurate Whisper STT API (Linux / macOS). Windows: use api.bat
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/venv/bin/python"

if [[ ! -x "$PY" ]]; then
  echo "error: $PY not found."
  echo "Create the environment first:"
  echo "  ./setup.sh"
  exit 1
fi

"$PY" "$ROOT/run.py" api

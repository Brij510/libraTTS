#!/usr/bin/env bash
# Serve the accurate Whisper STT web UI (Linux / macOS). Windows: use web.bat
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/venv/bin/python"

if [[ ! -x "$PY" ]]; then
  echo "error: $PY not found. Run ./setup.sh first."
  exit 1
fi

"$PY" "$ROOT/run.py" web

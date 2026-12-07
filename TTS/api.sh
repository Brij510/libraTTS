#!/usr/bin/env bash
# Start the Libra TTS HTTP API (Linux / macOS).  Windows: use api.bat or api.ps1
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

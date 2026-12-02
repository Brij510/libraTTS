#!/usr/bin/env bash
# Serve the Libra TTS web UI on http://127.0.0.1:8080.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/venv/bin/python"
HOST="${LIBRA_WEB_HOST:-127.0.0.1}"
PORT="${LIBRA_WEB_PORT:-8080}"
API_PORT="${LIBRA_API_PORT:-8000}"

if [[ ! -x "$PY" ]]; then
  echo "error: $PY not found. See README.md for setup."
  exit 1
fi

echo "Libra TTS web  →  http://${HOST}:${PORT}"
echo "Expecting the API at http://${HOST}:${API_PORT} (change it from the page footer)."
"$PY" "$ROOT/web/serve.py" --host "$HOST" --port "$PORT"

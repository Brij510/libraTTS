#!/usr/bin/env bash
# Start the Libra TTS HTTP API on http://127.0.0.1:8000 (docs at /docs).
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/venv/bin/python"
HOST="${LIBRA_API_HOST:-127.0.0.1}"
PORT="${LIBRA_API_PORT:-8000}"

if [[ ! -x "$PY" ]]; then
  echo "error: $PY not found."
  echo "Create the venv first, then install Libra TTS:"
  echo "  python3 -m venv venv"
  echo "  venv/bin/pip install \"libra-tts[onnx,ja] @ https://github.com/ekambrar100/Libra-TTS/archive/refs/heads/main.zip\""
  exit 1
fi

if ! "$PY" -c 'import fastapi, uvicorn' >/dev/null 2>&1; then
  echo "Installing API dependencies (fastapi, uvicorn) into the venv…"
  "$PY" -m pip install -q --upgrade fastapi uvicorn
fi

echo "Libra TTS API  →  http://${HOST}:${PORT}   (interactive docs: /docs)"
echo "The first start downloads the ONNX model and can take a few minutes."
cd "$ROOT"
"$PY" -m uvicorn api.server:app --host "$HOST" --port "$PORT"

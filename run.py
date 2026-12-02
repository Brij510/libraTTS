"""Cross-platform launcher for Libra TTS.

    python run.py api     # FastAPI server (default http://127.0.0.1:8000)
    python run.py web     # web UI       (default http://127.0.0.1:8080)
    python run.py test    # render the test takes through the API

The shell / batch / PowerShell wrappers in this folder (api.sh, api.bat,
api.ps1, api.command, ...) are thin wrappers around this file, so the same
code path runs on Linux, macOS and Windows.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIRED_URL = "https://github.com/ekambrar100/Libra-TTS/archive/refs/heads/main.zip"


def venv_python() -> Path | None:
    """The virtual environment interpreter, on either platform."""
    for candidate in (ROOT / "venv" / "bin" / "python", ROOT / "venv" / "Scripts" / "python.exe"):
        if candidate.exists():
            return candidate
    return None


def missing_packages() -> list[str]:
    missing = []
    for module, package in (("libra_tts", "libra-tts"), ("fastapi", "fastapi"), ("uvicorn", "uvicorn")):
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    return missing


def ensure_dependencies() -> bool:
    missing = missing_packages()
    if not missing:
        return True
    if "libra-tts" in missing:
        print(
            "error: libra-tts is not installed in this Python environment.\n"
            "       Run the setup script for your platform first:\n"
            "         Linux/macOS : ./setup.sh\n"
            "         Windows     : setup.bat   (or setup.ps1)\n"
            f'       or: {sys.executable} -m pip install "libra-tts[onnx,ja] @ {REQUIRED_URL}"',
            file=sys.stderr,
        )
        return False
    print(f"Installing {', '.join(missing)} …", flush=True)
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "--upgrade", *missing],
        check=True,
    )
    return True


def start_api() -> int:
    host = os.environ.get("LIBRA_API_HOST", "127.0.0.1")
    port = int(os.environ.get("LIBRA_API_PORT", "8000"))
    if not ensure_dependencies():
        return 1
    sys.path.insert(0, str(ROOT))
    import uvicorn

    print(f"Libra TTS API  →  http://{host}:{port}   (interactive docs: /docs)", flush=True)
    print("The first start downloads the ONNX model and can take a few minutes.", flush=True)
    uvicorn.run("api.server:app", host=host, port=port)
    return 0


def start_web() -> int:
    host = os.environ.get("LIBRA_WEB_HOST", "127.0.0.1")
    port = int(os.environ.get("LIBRA_WEB_PORT", "8080"))
    api_port = os.environ.get("LIBRA_API_PORT", "8000")
    if not ensure_dependencies():
        return 1
    print(f"Libra TTS web  →  http://{host}:{port}", flush=True)
    print(f"Expecting the API at http://{host}:{api_port} (change it from the page footer).", flush=True)
    subprocess.run(
        [sys.executable, str(ROOT / "web" / "serve.py"), "--host", host, "--port", str(port)],
        check=True,
    )
    return 0


# ---------------------------------------------------------------- test takes

def api_health(host: str, port: int) -> dict | None:
    """The API's health report, or None when it is not reachable."""
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=10.0) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def port_is_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1.0)
        return probe.connect_ex((host, port)) == 0


def wait_until_ready(host: str, port: int, timeout: float = 900.0) -> dict:
    """Poll /api/health until the model is loaded."""
    deadline = time.monotonic() + timeout
    state = "starting"
    while True:
        health = api_health(host, port)
        if health:
            state = health.get("state", "?")
            if state == "ready":
                return health
            if state == "error":
                raise RuntimeError(f"the API failed to load the model: {health.get('message', '')}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"the API was not ready within {timeout:.0f} s (last state: {state})")
        print(f"  waiting for the model to load (state: {state})…", flush=True)
        time.sleep(min(5.0, remaining))


def render_tests(extra: list[str] | None = None) -> int:
    """Render the test takes through the API - which also proves the API works."""
    host = os.environ.get("LIBRA_API_HOST", "127.0.0.1")
    port = int(os.environ.get("LIBRA_API_PORT", "8000"))
    if not ensure_dependencies():
        return 1

    server: subprocess.Popen | None = None
    try:
        health = api_health(host, port)
        if health and health.get("state") == "ready":
            print(f"Using the API already running at http://{host}:{port}", flush=True)
        elif port_is_open(host, port):
            print(f"An API is already listening on {host}:{port} - waiting for it to load…", flush=True)
            health = wait_until_ready(host, port)
        else:
            print(f"Starting the API at http://{host}:{port} for the test run…", flush=True)
            server = subprocess.Popen(
                [sys.executable, str(ROOT / "run.py"), "api"],
                cwd=str(ROOT),
            )
            health = wait_until_ready(host, port)

        print(f"API ready (backend: {health.get('backend')}, loaded in {health.get('load_seconds')} s)\n", flush=True)
        env = dict(os.environ)
        env["LIBRA_API"] = f"http://{host}:{port}"
        result = subprocess.run(
            [sys.executable, str(ROOT / "test" / "generate.py"), *(extra or [])],
            cwd=str(ROOT),
            env=env,
        )
        return result.returncode
    finally:
        if server is not None:
            print("\nStopping the test API…", flush=True)
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] in ("-h", "--help", "help"):
        print(__doc__.strip())
        print("\nusage: python run.py [api|web|test]")
        return 0 if len(argv) > 1 else 1
    command = argv[1].lower()
    if command == "api":
        return start_api()
    if command == "web":
        return start_web()
    if command == "test":
        return render_tests(argv[2:])
    print(f"unknown command {command!r}; expected 'api', 'web' or 'test'", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except KeyboardInterrupt:
        print("\nstopped", flush=True)

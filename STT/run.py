"""Cross-platform launcher for Libra STT.

    python run.py api     # FastAPI server (default http://127.0.0.1:8001)
    python run.py web     # web UI       (default http://127.0.0.1:8081)
    python run.py test    # transcribe the sample WAV through the API

The shell and batch wrappers in this folder (api.sh, api.bat, web.sh,
web.bat) are thin wrappers around this file, so the same code path runs on
Linux, macOS and Windows.
"""

from __future__ import annotations

import importlib.util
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

REQUIRED_MODULES = (
    ("torch", "torch"),
    ("transformers", "transformers"),
    ("accelerate", "accelerate"),
    ("fastapi", "fastapi"),
    ("uvicorn", "uvicorn"),
    ("numpy", "numpy"),
    ("soundfile", "soundfile"),
    ("scipy", "scipy"),
    ("av", "av"),
    ("multipart", "python-multipart"),
    ("huggingface_hub", "huggingface-hub"),
    ("websockets", "websockets"),
)


def venv_python() -> Path | None:
    """The virtual environment interpreter, on either platform."""
    for candidate in (ROOT / "venv" / "bin" / "python", ROOT / "venv" / "Scripts" / "python.exe"):
        if candidate.exists():
            return candidate
    return None


def missing_packages() -> list[str]:
    missing: list[str] = []
    for module, package in REQUIRED_MODULES:
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(package)
    return missing


def ensure_dependencies() -> bool:
    missing = missing_packages()
    if not missing:
        return True
    print(
        "error: missing Python packages: " + ", ".join(missing) + "\n"
        "       Run the setup script for your platform first:\n"
        "         Linux/macOS : ./setup.sh\n"
        "         Windows     : setup.bat\n"
        f"       or: {sys.executable} -m pip install -r requirements.txt",
        file=sys.stderr,
    )
    return False


def api_endpoint() -> tuple[str, int]:
    host = os.environ.get("STT_API_HOST", "127.0.0.1")
    port = int(os.environ.get("STT_API_PORT", "8001"))
    return host, port


def display_host(host: str) -> str:
    return "127.0.0.1" if host in ("0.0.0.0", "::", "") else host


def start_api() -> int:
    host, port = api_endpoint()
    if not ensure_dependencies():
        return 1
    sys.path.insert(0, str(ROOT))
    import uvicorn

    print(f"Libra STT API  ->  http://{display_host(host)}:{port}   (interactive docs: /docs)", flush=True)
    print("The first start downloads openai/whisper-small (about 1 GB) and can take a while.", flush=True)
    print("Live microphone audio is processed locally; nothing is uploaded anywhere.", flush=True)
    uvicorn.run("api.server:app", host=host, port=port)
    return 0


def start_web() -> int:
    host = os.environ.get("STT_WEB_HOST", "127.0.0.1")
    port = int(os.environ.get("STT_WEB_PORT", "8081"))
    api_host, api_port = api_endpoint()
    print(f"Libra STT web  ->  http://{display_host(host)}:{port}", flush=True)
    print(
        f"Expecting the API at http://{display_host(api_host)}:{api_port} "
        "(change it from the page footer).",
        flush=True,
    )
    subprocess.run(
        [sys.executable, str(ROOT / "web" / "serve.py"), "--host", host, "--port", str(port)],
        check=True,
    )
    return 0


# ------------------------------------------------------------------ test run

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
        print(f"  waiting for the model to load (state: {state})...", flush=True)
        time.sleep(min(5.0, remaining))


def run_tests(extra: list[str] | None = None) -> int:
    """Transcribe the sample WAV through the API - which also proves the API works."""
    host, port = api_endpoint()
    if not ensure_dependencies():
        return 1

    server: subprocess.Popen | None = None
    try:
        health = api_health(host, port)
        if health and health.get("state") == "ready":
            print(f"Using the API already running at http://{host}:{port}", flush=True)
        elif port_is_open(host, port):
            print(f"An API is already listening on {host}:{port} - waiting for it to load...", flush=True)
            health = wait_until_ready(host, port)
        else:
            print(f"Starting the API at http://{host}:{port} for the test run...", flush=True)
            server = subprocess.Popen(
                [sys.executable, str(ROOT / "run.py"), "api"],
                cwd=str(ROOT),
            )
            health = wait_until_ready(host, port)

        print(
            f"API ready (device: {health.get('device')}, dtype: {health.get('dtype')}, "
            f"loaded in {health.get('load_seconds')} s)\n",
            flush=True,
        )
        env = dict(os.environ)
        env["STT_API"] = f"http://{host}:{port}"
        result = subprocess.run(
            [sys.executable, str(ROOT / "test" / "transcribe.py"), *(extra or [])],
            cwd=str(ROOT),
            env=env,
        )
        return result.returncode
    finally:
        if server is not None:
            print("\nStopping the test API...", flush=True)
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
        return run_tests(argv[2:])
    print(f"unknown command {command!r}; expected 'api', 'web' or 'test'", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except KeyboardInterrupt:
        print("\nstopped", flush=True)

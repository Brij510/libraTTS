r"""Transcribe the bundled sample through the accurate Whisper STT API.

The HTTP API is the source of truth. This script checks ``/api/health``, POSTs
``test/sample.wav`` to ``/api/transcribe`` and requires non-empty text.

Usage:
    venv/bin/python test/transcribe.py
    venv\Scripts\python.exe test\transcribe.py
    venv/bin/python test/transcribe.py --timestamps word
    venv/bin/python test/transcribe.py --task translate
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
import wave
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_API = os.environ.get("STT_API") or "http://{}:{}".format(
    os.environ.get("STT_API_HOST", "127.0.0.1"),
    os.environ.get("STT_API_PORT", "8010"),
)


def ascii_safe(text: str) -> str:
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def api_health(api: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{api}/api/health", timeout=10.0) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def wait_until_ready(api: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    last = ""
    while True:
        health = api_health(api)
        if health:
            state = health.get("state", "?")
            if state == "ready":
                return health
            if state == "error":
                raise RuntimeError(
                    "the API failed to load the model: "
                    + str(health.get("error") or health.get("message") or "")
                )
            last = state
        else:
            last = "not reachable"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"the API was not ready within {timeout:.0f} s (last state: {last})"
            )
        print(f"  waiting for the model (state: {last or 'starting'})...", flush=True)
        time.sleep(min(5.0, remaining))


def sample_info(path: Path) -> dict:
    with wave.open(str(path), "rb") as handle:
        return {
            "path": str(path),
            "bytes": path.stat().st_size,
            "duration": round(handle.getnframes() / handle.getframerate(), 2),
            "sample_rate": handle.getframerate(),
            "channels": handle.getnchannels(),
            "sample_width": handle.getsampwidth(),
        }


def multipart(fields: dict[str, str], filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----whisper-slow-" + uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode("ascii"))
    return b"".join(parts), boundary


def post_transcribe(api: str, path: Path, language: str, task: str, timestamps: str, chunk: str) -> dict:
    body, boundary = multipart(
        {
            "language": language,
            "task": task,
            "timestamps": timestamps,
            "chunk_length": chunk,
        },
        path.name,
        path.read_bytes(),
    )
    request = urllib.request.Request(
        f"{api}/api/transcribe",
        data=body,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=1800.0) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code} from the API: {detail}") from exc
    payload["client_elapsed_seconds"] = round(time.perf_counter() - started, 2)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test the accurate STT API")
    parser.add_argument("--api", default=DEFAULT_API)
    parser.add_argument("--file", type=Path, default=HERE / "sample.wav")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--task", default="transcribe", choices=("transcribe", "translate"))
    parser.add_argument("--timestamps", default="sentence", choices=("none", "sentence", "word"))
    parser.add_argument("--chunk", default="30", help="long-form window in seconds, or 0")
    parser.add_argument("--wait", type=float, default=0.0)
    parser.add_argument("--report", type=Path, default=HERE / "transcribe-report.json")
    args = parser.parse_args(argv)
    api = args.api.rstrip("/")

    health = api_health(api)
    if not health:
        print(f"error: the API at {api} is not reachable.", file=sys.stderr)
        return 1
    if health.get("state") != "ready":
        if args.wait > 0:
            health = wait_until_ready(api, args.wait)
        else:
            print(f"error: model state is {health.get('state')}; retry with --wait 900.", file=sys.stderr)
            return 1

    if not args.file.exists():
        print(f"error: sample not found: {args.file}", file=sys.stderr)
        return 1
    try:
        info = sample_info(args.file)
    except (OSError, wave.Error) as exc:
        print(f"error: could not inspect {args.file}: {exc}", file=sys.stderr)
        return 1

    print(f"API         : {api}")
    print(f"Model       : {health.get('model')} on {health.get('device')} ({health.get('dtype')})")
    print(f"Sample      : {info.get('path')} ({info.get('duration')} s)")
    print(f"Timestamps  : {args.timestamps}")
    print("Transcribing; accuracy mode can take longer than playback...", flush=True)

    try:
        result = post_transcribe(
            api, args.file, args.language, args.task, args.timestamps, args.chunk
        )
    except Exception as exc:  # noqa: BLE001
        print(f"error: transcription failed: {ascii_safe(exc)}", file=sys.stderr)
        return 1

    text = str(result.get("text") or "").strip()
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "api": api,
        "health": health,
        "sample": info,
        "request": {
            "language": args.language,
            "task": args.task,
            "timestamps": args.timestamps,
            "chunk_length": args.chunk,
        },
        "response": result,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("")
    print("Transcript  : " + (ascii_safe(text) if text else "(empty)"))
    print(f"Audio       : {result.get('duration_seconds')} s")
    print(f"Processing  : {result.get('processing_seconds')} s")
    print(f"Segments    : {len(result.get('segments') or [])}")
    print(f"Report      : {args.report}")
    if not text:
        print("error: the API returned empty text.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
